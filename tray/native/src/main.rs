// SPDX-License-Identifier: MPL-2.0
#![windows_subsystem = "windows"]
#![allow(unsafe_op_in_unsafe_fn)]
mod art;
mod profile;
use art::Image;
use profile::Profile;
use std::{
    cell::RefCell,
    path::PathBuf,
    ptr::{null, null_mut},
};
use windows_sys::Win32::{
    Foundation::*,
    Graphics::{Dwm::*, Gdi::*},
    System::{LibraryLoader::*, Threading::*},
    UI::{HiDpi::*, Input::KeyboardAndMouse::*, Shell::*, WindowsAndMessaging::*},
};
const TRAY: u32 = WM_APP + 10;
const CLOSE: u32 = WM_APP + 11;
const CAPTIONS: [&str; 3] = ["이어폰 · 보정 해제", "스피커 보정 적용", "설정 확인 필요"];
const MUTEX: &str = "Local\\ErisEQHotkeyV1";
fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}
fn fill<const N: usize>(dest: &mut [u16; N], s: &str) {
    for (a, b) in dest.iter_mut().take(N - 1).zip(s.encode_utf16()) {
        *a = b
    }
}
thread_local! {static APP:RefCell<Option<App>>=const{RefCell::new(None)};}
struct App {
    card: HWND,
    menu: HWND,
    profile: Profile<'static>,
    mode: usize,
    dpi: i32,
    taskbar: u32,
    icons: [HICON; 3],
    selected: i32,
    pressed: i32,
    visible: bool,
    silent: bool,
}
impl App {
    fn d(&self, n: i32) -> i32 {
        (n * self.dpi + 48) / 96
    }
    unsafe fn tray(&mut self, operation: u32, error: Option<&str>) -> bool {
        let mut data = NOTIFYICONDATAW {
            cbSize: size_of::<NOTIFYICONDATAW>() as u32,
            hWnd: self.card,
            uID: 1,
            uCallbackMessage: TRAY,
            hIcon: self.icons[self.mode],
            uFlags: NIF_ICON | NIF_MESSAGE | NIF_TIP,
            ..Default::default()
        };
        fill(
            &mut data.szTip,
            &format!("Eris EQ · {}  |  Ctrl+Alt+E", CAPTIONS[self.mode]),
        );
        if let Some(msg) = error {
            data.uFlags |= NIF_INFO;
            data.dwInfoFlags = NIIF_WARNING;
            fill(&mut data.szInfoTitle, "Eris EQ · 설정 확인 필요");
            fill(&mut data.szInfo, msg);
        }
        Shell_NotifyIconW(operation, &data) != 0
    }
    unsafe fn refresh(&mut self, change: bool, show: bool) {
        let result = self.profile.read(change);
        self.mode = result.as_ref().copied().unwrap_or(2);
        if !self.silent && !self.tray(NIM_MODIFY, result.as_ref().err().map(String::as_str)) {
            self.tray(NIM_ADD, result.as_ref().err().map(String::as_str));
        }
        if show || result.is_err() {
            self.popup(false)
        }
    }
    unsafe fn popup(&mut self, menu: bool) {
        let mut pt = POINT::default();
        GetCursorPos(&mut pt);
        let mut info = MONITORINFO {
            cbSize: size_of::<MONITORINFO>() as u32,
            ..Default::default()
        };
        GetMonitorInfoW(MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST), &mut info);
        let r = info.rcWork;
        let w = self.d(274);
        let h = self.d(if menu { 172 } else { 76 });
        let (hwnd, x, y, flags) = if menu {
            self.selected = -1;
            self.pressed = -1;
            self.visible = true;
            let x = pt.x.min(r.right - w).max(r.left);
            let y = if pt.y + h <= r.bottom {
                pt.y
            } else {
                (pt.y - h).max(r.top)
            };
            (self.menu, x, y, SWP_SHOWWINDOW)
        } else {
            (
                self.card,
                (r.left + r.right - w) / 2,
                r.top + self.d(42),
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
        };
        SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, flags);
        InvalidateRect(hwnd, null(), 0);
        if menu {
            SetForegroundWindow(hwnd);
            SetFocus(hwnd);
        } else {
            SetTimer(hwnd, 1, 1800, None);
        }
    }
    unsafe fn hide(&mut self) {
        self.visible = false;
        self.pressed = -1;
        ShowWindow(self.menu, SW_HIDE);
    }
    unsafe fn choose(&mut self, index: i32) {
        self.hide();
        match index {
            0 => self.refresh(true, true),
            1 => self.refresh(false, true),
            2 => PostQuitMessage(0),
            _ => {}
        }
    }
    fn row(&self, l: isize) -> i32 {
        let x = l as i16 as i32;
        let y = (l >> 16) as i16 as i32;
        if x < 0 || x >= self.d(274) || y < self.d(4) || y >= self.d(168) {
            -1
        } else if y < self.d(84) {
            0
        } else if y < self.d(126) {
            1
        } else {
            2
        }
    }
    unsafe fn hover(&mut self, i: i32) {
        if i != self.selected {
            self.selected = i;
            InvalidateRect(self.menu, null(), 0);
        }
    }
    unsafe fn event(&mut self, h: HWND, m: u32, w: usize, l: isize) -> Option<isize> {
        let menu = h == self.menu;
        match m {
            WM_HOTKEY if w == 1 => {
                self.hide();
                self.refresh(true, true);
            }
            WM_TIMER if !menu => {
                KillTimer(h, 1);
                ShowWindow(h, SW_HIDE);
            }
            WM_CLOSE => {
                if menu {
                    self.hide()
                } else {
                    PostQuitMessage(0)
                }
            }
            WM_QUERYENDSESSION => return Some(1),
            WM_ENDSESSION if w != 0 => PostQuitMessage(0),
            WM_ERASEBKGND => return Some(1),
            WM_NCHITTEST if !menu => return Some(HTTRANSPARENT as isize),
            WM_PAINT => {
                let mut ps = PAINTSTRUCT::default();
                let dc = BeginPaint(h, &mut ps);
                let id = if menu {
                    130 + self.mode * 4 + (self.selected + 1) as usize
                } else {
                    120 + self.mode
                };
                let mut r = RECT::default();
                GetClientRect(h, &mut r);
                if let Ok(img) = Image::read(id) {
                    img.draw(dc, r.right, r.bottom)
                }
                EndPaint(h, &ps);
            }
            TRAY => match l as u32 {
                WM_LBUTTONUP => {
                    self.hide();
                    self.refresh(false, true);
                }
                WM_RBUTTONUP => {
                    self.refresh(false, false);
                    self.popup(true);
                }
                _ => {}
            },
            WM_ACTIVATE if menu && (w & 65535) == 0 => {
                PostMessageW(h, CLOSE, 0, 0);
            }
            CLOSE if menu && self.visible && GetForegroundWindow() != h => self.hide(),
            WM_MOUSEMOVE if menu => {
                let mut t = TRACKMOUSEEVENT {
                    cbSize: size_of::<TRACKMOUSEEVENT>() as u32,
                    dwFlags: TME_LEAVE,
                    hwndTrack: h,
                    dwHoverTime: 0,
                };
                TrackMouseEvent(&mut t);
                self.hover(self.row(l));
            }
            0x02a3 if menu => {
                self.pressed = -1;
                self.hover(-1);
            }
            WM_LBUTTONDOWN if menu => self.pressed = self.row(l),
            WM_LBUTTONUP if menu && self.visible => {
                let i = self.row(l);
                if i >= 0 && i == self.pressed {
                    self.choose(i)
                }
                self.pressed = -1;
            }
            WM_KEYDOWN if menu && self.visible => match w as u16 {
                VK_ESCAPE => self.hide(),
                VK_UP => self.hover(if self.selected <= 0 {
                    2
                } else {
                    self.selected - 1
                }),
                VK_DOWN => self.hover((self.selected + 1) % 3),
                VK_RETURN | VK_SPACE if self.selected >= 0 => self.choose(self.selected),
                _ => {}
            },
            n if n == self.taskbar && n != 0 && !self.silent => {
                self.tray(NIM_ADD, None);
            }
            _ => return None,
        }
        Some(0)
    }
}
unsafe extern "system" fn proc(h: HWND, m: u32, w: usize, l: isize) -> isize {
    APP.with(|a| a.try_borrow_mut().ok()?.as_mut()?.event(h, m, w, l))
        .unwrap_or_else(|| DefWindowProcW(h, m, w, l))
}
unsafe fn window(inst: HINSTANCE, class: *const u16, extra: u32) -> Result<HWND, String> {
    let h = CreateWindowExW(
        WS_EX_TOOLWINDOW | WS_EX_TOPMOST | extra,
        class,
        wide("Eris EQ").as_ptr(),
        WS_POPUP,
        0,
        0,
        0,
        0,
        null_mut(),
        null_mut(),
        inst,
        null(),
    );
    if h.is_null() {
        return Err("창을 만들지 못했습니다.".into());
    }
    let round = 2i32;
    DwmSetWindowAttribute(h, 33, (&round as *const i32).cast(), 4);
    Ok(h)
}
unsafe fn run(arg: &str) -> Result<i32, String> {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_SYSTEM_AWARE);
    let dpi = GetDpiForSystem() as i32;
    if arg == "--preview" {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        art::preview(&exe.with_file_name("preview.png"), dpi)?;
        return Ok(0);
    }
    let config =
        PathBuf::from(std::env::var_os("ProgramFiles").ok_or("ProgramFiles 경로가 없습니다.")?)
            .join(r"EqualizerAPO\config\config.txt");
    let profile = Profile::parse(config, art::resource(100)?)?;
    let mode = profile.read(false)?;
    if arg == "--check" {
        return Ok(if mode == 1 { 0 } else { 10 });
    }
    let silent = arg == "--smoke";
    if !silent {
        let lock = CreateMutexW(null(), 0, wide(MUTEX).as_ptr());
        if lock.is_null() {
            return Err("실행 상태를 확인할 수 없습니다.".into());
        }
        if GetLastError() == ERROR_ALREADY_EXISTS {
            return Ok(3);
        }
    }
    let inst = GetModuleHandleW(null());
    let class = wide("ErisEQ.Native.v1");
    let wc = WNDCLASSW {
        lpfnWndProc: Some(proc),
        hInstance: inst,
        hCursor: LoadCursorW(null_mut(), IDC_ARROW),
        lpszClassName: class.as_ptr(),
        ..Default::default()
    };
    if RegisterClassW(&wc) == 0 {
        return Err("트레이 초기화에 실패했습니다.".into());
    }
    let card = window(inst, class.as_ptr(), WS_EX_NOACTIVATE | WS_EX_TRANSPARENT)?;
    let menu = window(inst, class.as_ptr(), 0)?;
    let mut a = App {
        card,
        menu,
        profile,
        mode,
        dpi,
        taskbar: RegisterWindowMessageW(wide("TaskbarCreated").as_ptr()),
        icons: [art::icon(0)?, art::icon(1)?, art::icon(2)?],
        selected: -1,
        pressed: -1,
        visible: false,
        silent,
    };
    if silent {
        for i in 120..=141 {
            if i <= 122 || i >= 130 {
                Image::read(i)?;
            }
        }
        std::thread::sleep(std::time::Duration::from_secs(14));
        return Ok(0);
    }
    if RegisterHotKey(card, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x45) == 0 {
        return Err("Ctrl+Alt+E 등록 실패. 다른 단축키 앱을 확인하세요.".into());
    }
    if !a.tray(NIM_ADD, None) {
        UnregisterHotKey(card, 1);
        return Err("트레이 아이콘을 등록하지 못했습니다.".into());
    }
    APP.with(|cell| cell.replace(Some(a)));
    let mut msg = MSG::default();
    while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    let mut a = APP.with(|cell| cell.take()).unwrap();
    a.tray(NIM_DELETE, None);
    UnregisterHotKey(card, 1);
    for i in a.icons {
        DestroyIcon(i);
    }
    DestroyWindow(menu);
    DestroyWindow(card);
    Ok(0)
}
fn main() {
    let arg = std::env::args().nth(1).unwrap_or_default();
    if !matches!(arg.as_str(), "" | "--check" | "--preview" | "--smoke") {
        std::process::exit(1)
    }
    let rc = unsafe { run(&arg) }.unwrap_or_else(|err| {
        if arg.is_empty() {
            unsafe {
                MessageBoxW(
                    null_mut(),
                    wide(&err).as_ptr(),
                    wide("Eris EQ · 확인 필요").as_ptr(),
                    MB_ICONWARNING,
                );
            }
        }
        2
    });
    std::process::exit(rc)
}
