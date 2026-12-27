"""주소를 터미널 QR 코드로 그린다. reportlab에 들어 있는 인코더를 쓴다."""
import sys

from reportlab.graphics.barcode.qr import QrCodeWidget

w = QrCodeWidget(sys.argv[1], barLevel="L")
w.draw()
n = w.qr.getModuleCount()
dark = lambda r, c: 0 <= r < n and 0 <= c < n and w.qr.isDark(r, c)
for r in range(-2, n + 2, 2):
    # 글자색에 기대지 않도록 흰 바탕과 검은 점을 직접 지정한다
    print("\033[30;107m" + "".join(" ▄▀█"[2 * dark(r, c) + dark(r + 1, c)] for c in range(-2, n + 2)) + "\033[0m")
