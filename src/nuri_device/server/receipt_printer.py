"""Submit saved receipts to a configured Windows printer queue without a dialog."""

from __future__ import annotations

import ctypes
import logging
import struct
import sys
from ctypes import wintypes
from functools import cache
from typing import TYPE_CHECKING

from .receipt_layout import ReceiptLayoutError, render_receipt

if TYPE_CHECKING:
    from PIL.Image import Image

    from .demo_receipts import SavedReceipt


class ReceiptPrintError(RuntimeError):
    """An actionable failure to submit a receipt to the Windows spooler."""


_LOG = logging.getLogger(__name__)
_SETUP_ERROR = (
    "영수증 프린터를 사용할 수 없습니다. "
    "Windows 프린터 이름, 드라이버 및 용지 설정을 확인해 주세요."
)
_SUBMIT_ERROR = (
    "영수증을 인쇄 대기열에 접수하지 못했습니다. Windows 인쇄 대기열과 프린터 연결을 확인해 주세요."
)

# Win32 printer status and attribute flags (not all drivers report every fault).
_PRINTER_STATUS_PAPER_JAM = 0x0008
_PRINTER_STATUS_PAPER_OUT = 0x0010
_PRINTER_STATUS_PAPER_PROBLEM = 0x0040
_PRINTER_STATUS_OFFLINE = 0x0080
_PRINTER_ATTRIBUTE_WORK_OFFLINE = 0x0400

# GetDeviceCaps indices and StretchDIBits options.
_HORZRES, _VERTRES = 8, 10
_LOGPIXELSX, _LOGPIXELSY = 88, 90
_COLORONCOLOR, _DIB_RGB_COLORS, _SRCCOPY = 3, 0, 0x00CC0020


class _DocInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_int),
        ("lpszDocName", wintypes.LPCWSTR),
        ("lpszOutput", wintypes.LPCWSTR),
        ("lpszDatatype", wintypes.LPCWSTR),
        ("fwType", wintypes.DWORD),
    ]


@cache
def _gdi() -> ctypes.WinDLL:
    # Use native calls for the print transaction so we can check the returned
    # job ID, page/document results and scan-line count directly.
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    signatures = (
        (
            gdi.CreateDCW,
            wintypes.HDC,
            (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p),
        ),
        (gdi.DeleteDC, wintypes.BOOL, (wintypes.HDC,)),
        (gdi.GetDeviceCaps, ctypes.c_int, (wintypes.HDC, ctypes.c_int)),
        (gdi.StartDocW, ctypes.c_int, (wintypes.HDC, ctypes.POINTER(_DocInfo))),
        (gdi.StartPage, ctypes.c_int, (wintypes.HDC,)),
        (gdi.SetStretchBltMode, ctypes.c_int, (wintypes.HDC, ctypes.c_int)),
        (
            gdi.StretchDIBits,
            ctypes.c_int,
            (
                wintypes.HDC,
                *(ctypes.c_int,) * 8,
                ctypes.c_char_p,
                ctypes.c_char_p,
                wintypes.UINT,
                wintypes.DWORD,
            ),
        ),
        (gdi.EndPage, ctypes.c_int, (wintypes.HDC,)),
        (gdi.EndDoc, ctypes.c_int, (wintypes.HDC,)),
        (gdi.AbortDoc, ctypes.c_int, (wintypes.HDC,)),
    )
    for function, restype, argtypes in signatures:
        function.restype = restype
        function.argtypes = argtypes
    return gdi


def _draw_receipt(
    gdi: ctypes.WinDLL, dc: int, image: Image, target_width: int, target_height: int
) -> None:
    if image.mode != "1":
        # No dithering around text edges or inside the QR modules.
        image = image.convert("1", dither=0)
    width, height = image.size
    stride = ((width + 31) // 32) * 4
    pixels = image.tobytes("raw", "1", stride, 1)
    # Top-down, 1-bit BI_RGB BITMAPINFO with a black/white RGBQUAD palette.
    info = struct.pack(
        "<IiiHHIIiiIIII", 40, width, -height, 1, 1, 0, len(pixels), 0, 0, 2, 0, 0, 0x00FFFFFF,
    )
    if not gdi.SetStretchBltMode(dc, _COLORONCOLOR):
        raise ReceiptPrintError(_SUBMIT_ERROR)
    copied = gdi.StretchDIBits(
        dc, 0, 0, target_width, target_height, 0, 0, width, height,
        pixels, info, _DIB_RGB_COLORS, _SRCCOPY,
    )
    if copied <= 0:
        raise ReceiptPrintError(_SUBMIT_ERROR)


class ReceiptPrinter:
    """A Windows queue selected by the kiosk configuration, not by a client."""

    def __init__(self, queue: str) -> None:
        """Use the exact queue name configured by the operator."""
        self._queue = queue

    def submit(self, receipt: SavedReceipt) -> int:
        """Return a completed spool submission's job ID, not proof of paper output."""
        # OpenPrinter(None) would select the local print server, and embedded NULs
        # could silently truncate the configured queue name at the Win32 boundary.
        if sys.platform != "win32" or not self._queue.strip() or "\0" in self._queue:
            raise ReceiptPrintError(_SETUP_ERROR)
        try:
            import pywintypes
            import win32print

            gdi = _gdi()
        except (ImportError, OSError) as exc:
            raise ReceiptPrintError(_SETUP_ERROR) from exc

        try:
            printer = win32print.OpenPrinter(self._queue)
            try:
                info = win32print.GetPrinter(printer, 2)
            finally:
                try:
                    win32print.ClosePrinter(printer)
                except pywintypes.error:
                    _LOG.warning("Could not close the receipt printer handle", exc_info=True)
        except pywintypes.error as exc:
            raise ReceiptPrintError(_SETUP_ERROR) from exc

        if info["Attributes"] & _PRINTER_ATTRIBUTE_WORK_OFFLINE:
            raise ReceiptPrintError(
                'Windows 인쇄 대기열에서 "오프라인으로 프린터 사용"을 해제해 주세요.'
            )
        status = info["Status"]
        if status & _PRINTER_STATUS_PAPER_OUT:
            raise ReceiptPrintError(
                "영수증 용지가 없습니다. 롤 용지를 넣고 프린터 덮개를 닫아 주세요."
            )
        if status & (_PRINTER_STATUS_PAPER_JAM | _PRINTER_STATUS_PAPER_PROBLEM):
            raise ReceiptPrintError(
                "영수증 프린터의 용지 걸림과 롤 용지 장착 상태를 확인해 주세요."
            )
        if status & _PRINTER_STATUS_OFFLINE:
            raise ReceiptPrintError(
                "영수증 프린터가 오프라인입니다. 프린터 전원과 연결을 확인해 주세요."
            )
        ports = info["pPortName"].upper().split(",")
        if any(port.strip() in {"FILE:", "PORTPROMPT:"} for port in ports):
            raise ReceiptPrintError(
                "파일 저장을 묻는 프린터입니다. "
                "Windows에서 실제 영수증 프린터 대기열을 지정해 주세요."
            )

        # No override DEVMODE: use the named queue's configured form and resolution.
        dc = gdi.CreateDCW("WINSPOOL", self._queue, None, None)
        if not dc:
            raise ReceiptPrintError(_SETUP_ERROR)
        try:
            # In the default printer DC mapping, (0, 0) is the printable origin,
            # not the physical corner. HORZRES/VERTRES already exclude hard margins.
            printable_width = gdi.GetDeviceCaps(dc, _HORZRES)
            printable_height = gdi.GetDeviceCaps(dc, _VERTRES)
            dpi_x = gdi.GetDeviceCaps(dc, _LOGPIXELSX)
            dpi_y = gdi.GetDeviceCaps(dc, _LOGPIXELSY)
            dpi = min(dpi_x, dpi_y)
            if dpi <= 0:
                raise ReceiptPrintError(_SETUP_ERROR)
            width = printable_width * dpi // dpi_x
            max_height = printable_height * dpi // dpi_y
            if min(width, max_height) <= 0:
                raise ReceiptPrintError(_SETUP_ERROR)
            try:
                image = render_receipt(receipt, width, max_height, dpi)
            except ReceiptLayoutError as exc:
                raise ReceiptPrintError(str(exc)) from exc

            # Map square logical pixels independently to the two device axes.
            target_width = (image.width * dpi_x + dpi // 2) // dpi
            target_height = (image.height * dpi_y + dpi // 2) // dpi
            doc = _DocInfo(ctypes.sizeof(_DocInfo), "누리 영수증", None, None, 0)
            job = gdi.StartDocW(dc, ctypes.byref(doc))
            if job <= 0:
                raise ReceiptPrintError(_SUBMIT_ERROR)
            completed = False
            try:
                if gdi.StartPage(dc) <= 0:
                    raise ReceiptPrintError(_SUBMIT_ERROR)
                _draw_receipt(gdi, dc, image, target_width, target_height)
                if gdi.EndPage(dc) <= 0 or gdi.EndDoc(dc) <= 0:
                    raise ReceiptPrintError(_SUBMIT_ERROR)
                completed = True
            finally:
                if not completed and gdi.AbortDoc(dc) <= 0:
                    _LOG.warning("Could not abort an incomplete receipt print job (job %d)", job)
            return job
        finally:
            if not gdi.DeleteDC(dc):
                _LOG.warning("Could not delete the receipt printer device context")
