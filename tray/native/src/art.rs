// SPDX-License-Identifier: MPL-2.0
use std::{
    io::Cursor,
    path::Path,
    ptr::{null, null_mut},
};
use windows_sys::Win32::{Graphics::Gdi::*, System::LibraryLoader::*, UI::WindowsAndMessaging::*};
pub fn resource(id: usize) -> Result<&'static [u8], String> {
    unsafe {
        let m = GetModuleHandleW(null());
        let entry = FindResourceW(m, id as _, 10usize as _ /* RT_RCDATA */);
        if !entry.is_null() {
            let n = SizeofResource(m, entry);
            let ptr = LockResource(LoadResource(m, entry));
            if !ptr.is_null() && n > 0 {
                return Ok(std::slice::from_raw_parts(ptr.cast(), n as usize));
            }
        }
        Err(format!("앱 리소스 {id}를 읽을 수 없습니다."))
    }
}
pub struct Image {
    width: i32,
    height: i32,
    data: Vec<u8>,
}
impl Image {
    pub fn read(id: usize) -> Result<Self, String> {
        let mut decoder = png::Decoder::new(Cursor::new(resource(id)?));
        decoder.set_transformations(png::Transformations::normalize_to_color8());
        let mut reader = decoder.read_info().map_err(|e| e.to_string())?;
        let mut data = vec![0; reader.output_buffer_size()];
        let info = reader.next_frame(&mut data).map_err(|e| e.to_string())?;
        if info.color_type != png::ColorType::Rgba {
            return Err("이미지 형식을 확인하세요.".into());
        }
        for p in data.as_chunks_mut::<4>().0 {
            p.swap(0, 2);
        }
        Ok(Self {
            width: info.width as i32,
            height: info.height as i32,
            data,
        })
    }
    pub fn draw(&self, dc: HDC, w: i32, h: i32) {
        let info = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: self.width,
                biHeight: -self.height,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                ..Default::default()
            },
            ..Default::default()
        };
        unsafe {
            SetStretchBltMode(dc, HALFTONE);
            SetBrushOrgEx(dc, 0, 0, null_mut());
            StretchDIBits(
                dc,
                0,
                0,
                w,
                h,
                0,
                0,
                self.width,
                self.height,
                self.data.as_ptr().cast(),
                &info,
                DIB_RGB_COLORS,
                SRCCOPY,
            );
        }
    }
}
pub fn icon(mode: usize) -> Result<HICON, String> {
    let bytes = resource(110 + mode)?;
    let size = unsafe { GetSystemMetrics(SM_CXSMICON) };
    let icon = unsafe {
        CreateIconFromResourceEx(
            bytes.as_ptr(),
            bytes.len() as u32,
            1,
            0x30000,
            size,
            size,
            0,
        )
    };
    if icon.is_null() {
        return Err("트레이 아이콘을 읽지 못했습니다.".into());
    }
    Ok(icon)
}
pub fn preview(path: &Path, dpi: i32) -> Result<(), String> {
    let d = |x: i32| (x * dpi + 48) / 96;
    let menu = Image::read(134)?;
    let w = menu.width * 2 + d(36);
    let h = menu.height + d(24);
    let mut data = [16, 13, 12, 255].repeat((w * h) as usize);
    for (id, x, y) in [
        (134, d(10), d(10)),
        (120, menu.width + d(24), d(10)),
        (121, menu.width + d(24), d(96)),
        (110, menu.width + d(32), d(176)),
        (111, menu.width + d(62), d(176)),
    ] {
        let image = Image::read(id)?;
        for row in 0..image.height.min(h - y) {
            for col in 0..image.width.min(w - x) {
                let s = ((row * image.width + col) * 4) as usize;
                let t = (((y + row) * w + x + col) * 4) as usize;
                for k in 0..3 {
                    let a = image.data[s + 3] as u32;
                    data[t + k] =
                        ((image.data[s + k] as u32 * a + data[t + k] as u32 * (255 - a) + 127)
                            / 255) as u8;
                }
            }
        }
    }
    for pixel in data.as_chunks_mut::<4>().0 {
        pixel.swap(0, 2)
    }
    let file = std::fs::File::create(path).map_err(|e| e.to_string())?;
    let mut encoder = png::Encoder::new(file, w as u32, h as u32);
    encoder.set_color(png::ColorType::Rgba);
    encoder.set_depth(png::BitDepth::Eight);
    let mut writer = encoder.write_header().map_err(|e| e.to_string())?;
    writer.write_image_data(&data).map_err(|e| e.to_string())
}
