"""Chamadas às DLLs do Windows via ctypes: captura de tela, janelas, teclado/mouse,
área de transferência, atalhos globais e janela fora das capturas."""
import ctypes as C
import ctypes.wintypes as W
import os
import queue
import threading
import time

import numpy as np

user32 = C.WinDLL("user32", use_last_error=True)
gdi32 = C.WinDLL("gdi32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)
advapi32 = C.WinDLL("advapi32", use_last_error=True)
shell32 = C.WinDLL("shell32", use_last_error=True)

H = C.c_void_p


def _f(dll, nome, res, *args):
    f = getattr(dll, nome)
    f.restype = res
    f.argtypes = list(args)
    return f


GetDC = _f(user32, "GetDC", H, H)
ReleaseDC = _f(user32, "ReleaseDC", C.c_int, H, H)
CreateCompatibleDC = _f(gdi32, "CreateCompatibleDC", H, H)
CreateCompatibleBitmap = _f(gdi32, "CreateCompatibleBitmap", H, H, C.c_int, C.c_int)
SelectObject = _f(gdi32, "SelectObject", H, H, H)
BitBlt = _f(gdi32, "BitBlt", W.BOOL, H, C.c_int, C.c_int, C.c_int, C.c_int, H, C.c_int, C.c_int, W.DWORD)
DeleteDC = _f(gdi32, "DeleteDC", W.BOOL, H)
DeleteObject = _f(gdi32, "DeleteObject", W.BOOL, H)
GetDIBits = _f(gdi32, "GetDIBits", C.c_int, H, H, W.UINT, W.UINT, H, H, W.UINT)

GetForegroundWindow = _f(user32, "GetForegroundWindow", H)
SetForegroundWindow = _f(user32, "SetForegroundWindow", W.BOOL, H)
GetWindowThreadProcessId = _f(user32, "GetWindowThreadProcessId", W.DWORD, H, C.POINTER(W.DWORD))
IsWindow = _f(user32, "IsWindow", W.BOOL, H)
IsWindowVisible = _f(user32, "IsWindowVisible", W.BOOL, H)
IsIconic = _f(user32, "IsIconic", W.BOOL, H)
ShowWindow = _f(user32, "ShowWindow", W.BOOL, H, C.c_int)
GetClientRect = _f(user32, "GetClientRect", W.BOOL, H, C.POINTER(W.RECT))
ClientToScreen = _f(user32, "ClientToScreen", W.BOOL, H, C.POINTER(W.POINT))
GetParent = _f(user32, "GetParent", H, H)
GetAncestor = _f(user32, "GetAncestor", H, H, W.UINT)
EnumWindowsProc = C.WINFUNCTYPE(W.BOOL, H, H)
EnumWindows = _f(user32, "EnumWindows", W.BOOL, EnumWindowsProc, H)
SetCursorPos = _f(user32, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
GetCursorPos = _f(user32, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
MapVirtualKeyW = _f(user32, "MapVirtualKeyW", W.UINT, W.UINT, W.UINT)
VkKeyScanW = _f(user32, "VkKeyScanW", C.c_short, W.WCHAR)
RegisterHotKey = _f(user32, "RegisterHotKey", W.BOOL, H, C.c_int, W.UINT, W.UINT)
UnregisterHotKey = _f(user32, "UnregisterHotKey", W.BOOL, H, C.c_int)
GetMessageW = _f(user32, "GetMessageW", W.BOOL, C.POINTER(W.MSG), H, W.UINT, W.UINT)
PostThreadMessageW = _f(user32, "PostThreadMessageW", W.BOOL, W.DWORD, W.UINT, W.WPARAM, W.LPARAM)
SetWindowDisplayAffinity = _f(user32, "SetWindowDisplayAffinity", W.BOOL, H, W.DWORD)
GetWindowLongPtrW = _f(user32, "GetWindowLongPtrW", C.c_ssize_t, H, C.c_int)
SetWindowLongPtrW = _f(user32, "SetWindowLongPtrW", C.c_ssize_t, H, C.c_int, C.c_ssize_t)
SetLayeredWindowAttributes = _f(user32, "SetLayeredWindowAttributes", W.BOOL, H, W.DWORD, C.c_ubyte, W.DWORD)
OpenClipboard = _f(user32, "OpenClipboard", W.BOOL, H)
CloseClipboard = _f(user32, "CloseClipboard", W.BOOL)
IsClipboardFormatAvailable = _f(user32, "IsClipboardFormatAvailable", W.BOOL, W.UINT)
GetClipboardData = _f(user32, "GetClipboardData", H, W.UINT)
GetSystemMetrics = _f(user32, "GetSystemMetrics", C.c_int, C.c_int)

OpenProcess = _f(kernel32, "OpenProcess", H, W.DWORD, W.BOOL, W.DWORD)
CloseHandle = _f(kernel32, "CloseHandle", W.BOOL, H)
QueryFullProcessImageNameW = _f(kernel32, "QueryFullProcessImageNameW", W.BOOL, H, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD))
GlobalLock = _f(kernel32, "GlobalLock", H, H)
GlobalUnlock = _f(kernel32, "GlobalUnlock", W.BOOL, H)
GlobalSize = _f(kernel32, "GlobalSize", C.c_size_t, H)
GetCurrentThreadId = _f(kernel32, "GetCurrentThreadId", W.DWORD)
CreateMutexW = _f(kernel32, "CreateMutexW", H, H, W.BOOL, W.LPCWSTR)
WaitForSingleObject = _f(kernel32, "WaitForSingleObject", W.DWORD, H, W.DWORD)
OpenProcessToken = _f(advapi32, "OpenProcessToken", W.BOOL, H, W.DWORD, C.POINTER(H))
GetTokenInformation = _f(advapi32, "GetTokenInformation", W.BOOL, H, C.c_int, H, W.DWORD, C.POINTER(W.DWORD))
IsUserAnAdmin = _f(shell32, "IsUserAnAdmin", W.BOOL)
ShellExecuteW = _f(shell32, "ShellExecuteW", H, H, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_int)

SRCCOPY = 0x00CC0020
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0, 0x11
GWL_EXSTYLE, WS_EX_TRANSPARENT, WS_EX_LAYERED = -20, 0x20, 0x80000
WM_HOTKEY, WM_APP = 0x0312, 0x8000
MEU_PID = os.getpid()


def tornar_dpi_aware():
    """Coordenadas em pixels físicos (captura e clique batem com a tela real)."""
    try:
        C.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def eh_admin():
    try:
        return bool(IsUserAnAdmin())
    except Exception:
        return False


# ---------------------------------------------------------------- captura

class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
                ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
                ("biClrImportant", W.DWORD)]


def capturar(x, y, w, h):
    """Retângulo da tela (pixels físicos) como imagem BGR numpy."""
    w, h = max(1, int(w)), max(1, int(h))
    buf = np.zeros((h, w, 4), np.uint8)    # tela bloqueada/UAC: a cópia falha e o quadro fica preto
    hdc = GetDC(None)
    mem = CreateCompatibleDC(hdc)
    bmp = CreateCompatibleBitmap(hdc, w, h)
    try:                                    # libera os objetos do Windows mesmo se algo falhar no meio
        antigo = SelectObject(mem, bmp)
        BitBlt(mem, 0, 0, w, h, hdc, int(x), int(y), SRCCOPY)
        SelectObject(mem, antigo)
        bmi = BITMAPINFOHEADER(40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        GetDIBits(hdc, bmp, 0, h, buf.ctypes.data, C.addressof(bmi), 0)
    finally:
        if bmp:
            DeleteObject(bmp)
        if mem:
            DeleteDC(mem)
        if hdc:
            ReleaseDC(None, hdc)
    return np.ascontiguousarray(buf[:, :, :3])


def tela_virtual():
    """(x, y, w, h) de todos os monitores."""
    return GetSystemMetrics(76), GetSystemMetrics(77), GetSystemMetrics(78), GetSystemMetrics(79)


# ---------------------------------------------------------------- janelas

def pid_da_janela(hwnd):
    pid = W.DWORD()
    GetWindowThreadProcessId(hwnd, C.byref(pid))
    return pid.value


def nome_processo_pid(pid):
    h = OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf = C.create_unicode_buffer(1024)
        n = W.DWORD(1024)
        return os.path.basename(buf.value) if QueryFullProcessImageNameW(h, 0, buf, C.byref(n)) else ""
    finally:
        CloseHandle(h)


def nome_processo(hwnd):
    return nome_processo_pid(pid_da_janela(hwnd)) if hwnd else ""


def normalizar_processo(s):
    """Aceita 'jogo', 'jogo.exe' ou 'ahk_exe jogo.exe' (config antiga)."""
    s = (s or "").strip()
    if s.lower().startswith("ahk_exe"):
        s = s[7:].strip()
    if s and not s.lower().endswith(".exe"):
        s += ".exe"
    return s


def area_cliente(hwnd):
    """(x, y, w, h) da área cliente em coordenadas de tela."""
    r = W.RECT()
    if not hwnd or not GetClientRect(hwnd, C.byref(r)):
        return (0, 0, 0, 0)
    p = W.POINT(0, 0)
    ClientToScreen(hwnd, C.byref(p))
    return (p.x, p.y, r.right - r.left, r.bottom - r.top)


def janela_do_processo(processo):
    """Maior janela visível do processo."""
    alvo = normalizar_processo(processo).lower()
    if not alvo:
        return None
    achadas = []

    @EnumWindowsProc
    def cb(hwnd, _):
        if IsWindowVisible(hwnd) and not IsIconic(hwnd) and nome_processo(hwnd).lower() == alvo:
            _, _, w, h = area_cliente(hwnd)
            achadas.append((w * h, hwnd))
        return True

    EnumWindows(cb, None)
    return max(achadas)[1] if achadas else None


def focar(hwnd):
    if IsIconic(hwnd):
        ShowWindow(hwnd, 9)
    SetForegroundWindow(hwnd)


def janela_elevada(hwnd):
    """True se o jogo roda como administrador e este processo não (o Windows bloqueia a entrada)."""
    if not hwnd or eh_admin():
        return False
    h = OpenProcess(0x1000, False, pid_da_janela(hwnd))
    if not h:
        return False
    try:
        tok = H()
        if not OpenProcessToken(h, 0x8, C.byref(tok)):
            return True
        try:
            elev, ret = W.DWORD(), W.DWORD()
            ok = GetTokenInformation(tok, 20, C.addressof(elev), 4, C.byref(ret))
            return bool(ok and elev.value)
        finally:
            CloseHandle(tok)
    finally:
        CloseHandle(h)


def janela_topo(widget_id):
    """HWND da janela de topo de um widget tkinter."""
    return GetAncestor(widget_id, 2) or widget_id


def excluir_da_captura(hwnd, excluir=True):
    """A janela continua visível, mas não aparece em capturas (nem atrapalha a busca)."""
    return bool(SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if excluir else WDA_NONE))


def transparencia(hwnd, alpha=1.0):
    """Só visual: deixa a janela semitransparente (1.0 = opaca)."""
    ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if not ex & WS_EX_LAYERED:
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
    SetLayeredWindowAttributes(hwnd, 0, max(30, min(255, int(255 * alpha))), 2)


def atravessar(hwnd, ligado):
    """Cliques passam pela janela até o jogo (só durante o clique automático)."""
    ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    novo = (ex | WS_EX_LAYERED | WS_EX_TRANSPARENT) if ligado else (ex & ~WS_EX_TRANSPARENT)
    if novo != ex:
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, novo)


def atravessando(hwnd):
    return bool(GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT)


def clique_atravessa(hwnd, ligado, alpha=0.85):
    """Compatibilidade: semitransparente + atravessável."""
    atravessar(hwnd, ligado)
    transparencia(hwnd, alpha if ligado else 1.0)


# ---------------------------------------------------------------- teclado e mouse (SendInput)

class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class KEYBDINPUT(C.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD), ("time", W.DWORD),
                ("dwExtraInfo", C.c_size_t)]


class _UNIAO(C.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("u", _UNIAO)]


SendInput = _f(user32, "SendInput", W.UINT, W.UINT, C.POINTER(INPUT), C.c_int)

_NOMES = {
    "space": 0x20, "espaco": 0x20, "espaço": 0x20, "enter": 0x0D, "return": 0x0D, "esc": 0x1B,
    "escape": 0x1B, "tab": 0x09, "backspace": 0x08, "shift": 0x10, "ctrl": 0x11, "control": 0x11,
    "alt": 0x12, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23,
    "pgup": 0x21, "pageup": 0x21, "pgdn": 0x22, "pagedown": 0x22, "insert": 0x2D, "ins": 0x2D,
    "delete": 0x2E, "del": 0x2E,
}
_ESTENDIDAS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E}


def codigo_tecla(nome):
    """'1', 'a', 'Space', 'F5', 'Numpad1'... -> virtual key (0 = desconhecida)."""
    nome = (nome or "").strip().strip("{}")
    if len(nome) == 1:
        c = nome.upper()
        if c.isdigit() or "A" <= c <= "Z":
            return ord(c)
        v = VkKeyScanW(nome)
        return 0 if v == -1 else v & 0xFF
    n = nome.lower()
    if n in _NOMES:
        return _NOMES[n]
    if n[:1] == "f" and n[1:].isdigit() and 1 <= int(n[1:]) <= 24:
        return 0x70 + int(n[1:]) - 1
    if n.startswith("numpad") and n[6:].isdigit() and 0 <= int(n[6:]) <= 9:
        return 0x60 + int(n[6:])
    return 0


def _enviar(*entradas):
    arr = (INPUT * len(entradas))(*entradas)
    SendInput(len(entradas), arr, C.sizeof(INPUT))


def tecla(nome, duracao_ms=30):
    vk = codigo_tecla(nome)
    if not vk:
        return False
    scan = MapVirtualKeyW(vk, 0)
    ext = 0x1 if vk in _ESTENDIDAS else 0
    _enviar(INPUT(1, _UNIAO(ki=KEYBDINPUT(vk, scan, 0x8 | ext, 0, 0))))           # scan code
    time.sleep(max(1, duracao_ms) / 1000)
    _enviar(INPUT(1, _UNIAO(ki=KEYBDINPUT(vk, scan, 0x8 | ext | 0x2, 0, 0))))     # solta
    return True


def clicar(x, y, atraso_ms=40):
    """Move (com pequeno 'hover') e clica com o botão esquerdo."""
    SetCursorPos(int(x) + 3, int(y) + 3)
    time.sleep(0.015)
    SetCursorPos(int(x), int(y))
    time.sleep(max(1, atraso_ms) / 1000)
    _enviar(INPUT(0, _UNIAO(mi=MOUSEINPUT(0, 0, 0, 0x02, 0, 0))))
    time.sleep(0.04)
    _enviar(INPUT(0, _UNIAO(mi=MOUSEINPUT(0, 0, 0, 0x04, 0, 0))))
    time.sleep(max(1, atraso_ms) / 1000)


def pos_mouse():
    p = W.POINT()
    GetCursorPos(C.byref(p))
    return p.x, p.y


def mover_mouse(x, y):
    SetCursorPos(int(x), int(y))


# ---------------------------------------------------------------- área de transferência

def imagem_copiada():
    """Imagem copiada (ex.: Win+Shift+S) como BGR numpy, ou None."""
    CF_DIB = 8
    if not IsClipboardFormatAvailable(CF_DIB) or not OpenClipboard(None):
        return None
    try:
        h = GetClipboardData(CF_DIB)
        if not h:
            return None
        p = GlobalLock(h)
        try:
            dados = C.string_at(p, GlobalSize(h))
        finally:
            GlobalUnlock(h)
    finally:
        CloseClipboard()

    hdr = BITMAPINFOHEADER.from_buffer_copy(dados[:40])
    w, h_, bpp, comp = hdr.biWidth, hdr.biHeight, hdr.biBitCount, hdr.biCompression
    if bpp not in (24, 32):
        return None
    desloc = hdr.biSize + (12 if comp == 3 and hdr.biSize == 40 else 0) + hdr.biClrUsed * 4
    passo = ((w * bpp + 31) // 32) * 4
    alt = abs(h_)
    px = np.frombuffer(dados, np.uint8, count=passo * alt, offset=desloc).reshape(alt, passo)
    px = px[:, : w * (bpp // 8)].reshape(alt, w, bpp // 8)[:, :, :3]
    if h_ > 0:
        px = px[::-1]
    return np.ascontiguousarray(px)


# ---------------------------------------------------------------- atalhos globais

def ler_atalho(s):
    """'F8', '^F8' (Ctrl), '!F8' (Alt), '+F8' (Shift), '#F8' (Win) -> (mods, vk) ou None."""
    s, mods = (s or "").strip(), 0
    while len(s) > 1 and s[0] in "^!+#":
        mods |= {"!": 1, "^": 2, "+": 4, "#": 8}[s[0]]
        s = s[1:]
    vk = codigo_tecla(s)
    return (mods, vk) if vk else None


class Atalhos(threading.Thread):
    """Thread com fila de mensagens própria para RegisterHotKey. Eventos vão para self.fila."""

    def __init__(self):
        super().__init__(daemon=True, name="Atalhos")
        self.fila = queue.Queue()
        self._desejados = {}
        self._tid = None
        self._pronto = threading.Event()
        self.start()
        self._pronto.wait(2)

    def definir(self, atalhos):
        """atalhos: {id: 'F8', ...}"""
        self._desejados = dict(atalhos)
        if self._tid:
            PostThreadMessageW(self._tid, WM_APP + 1, 0, 0)

    def _registrar(self):
        for i in range(1, 10):
            UnregisterHotKey(None, i)
        for i, texto in self._desejados.items():
            if not texto:
                continue
            a = ler_atalho(texto)
            if not a:
                self.fila.put(("erro", f"Atalho inválido: {texto}"))
            elif not RegisterHotKey(None, i, a[0] | 0x4000, a[1]):
                self.fila.put(("erro", f"Atalho {texto} já está em uso por outro programa "
                                       "(ex.: a versão antiga da ferramenta). Feche-o ou troque o atalho."))

    def run(self):
        self._tid = GetCurrentThreadId()
        msg = W.MSG()
        user32.PeekMessageW(C.byref(msg), None, 0, 0, 0)   # cria a fila desta thread
        self._pronto.set()
        while GetMessageW(C.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.fila.put(("atalho", int(msg.wParam)))
            elif msg.message == WM_APP + 1:
                self._registrar()


# ---------------------------------------------------------------- instância única / administrador

def instancia_unica(nome="Noctis.InstanciaUnica", espera_ms=3000):
    h = CreateMutexW(None, False, nome)
    r = WaitForSingleObject(h, espera_ms)
    return h if r in (0, 0x80) else None   # WAIT_OBJECT_0 / WAIT_ABANDONED


def reiniciar_como_admin(exe, parametros):
    return int(ShellExecuteW(None, "runas", exe, parametros, None, 1) or 0) > 32
