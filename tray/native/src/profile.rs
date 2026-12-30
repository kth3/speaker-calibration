// SPDX-License-Identifier: MPL-2.0
use std::{
    fs,
    io::{self, Write},
    os::windows::{
        ffi::OsStrExt,
        fs::{MetadataExt, OpenOptionsExt},
    },
    path::{Path, PathBuf},
    ptr::null,
};
use windows_sys::Win32::{Security::Cryptography::*, Storage::FileSystem::*};

type Result<T> = std::result::Result<T, String>;
fn hash(b: &[u8]) -> Result<[u8; 32]> {
    let mut h = [0; 32];
    let size = b.len().try_into().map_err(|_| "설정 파일이 너무 큽니다.")?;
    let code = unsafe {
        BCryptHash(
            BCRYPT_SHA256_ALG_HANDLE,
            null(),
            0,
            b.as_ptr(),
            size,
            h.as_mut_ptr(),
            32,
        )
    };
    if code != 0 {
        return Err("SHA-256 확인에 실패했습니다.".into());
    }
    Ok(h)
}
fn load(p: &Path) -> Result<Vec<u8>> {
    let info = fs::symlink_metadata(p).map_err(|e| e.to_string())?;
    if info.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err("config.txt가 링크입니다. 변경하지 않았습니다.".into());
    }
    fs::read(p).map_err(|e| e.to_string())
}
fn wide(path: &Path) -> Vec<u16> {
    path.as_os_str().encode_wide().chain(Some(0)).collect()
}
fn replace(path: &Path, before: &[u8], target: &[u8]) -> Result<()> {
    let mut nonce = [0; 16];
    if unsafe {
        BCryptGenRandom(
            std::ptr::null_mut(),
            nonce.as_mut_ptr(),
            16,
            BCRYPT_USE_SYSTEM_PREFERRED_RNG,
        )
    } != 0
    {
        return Err("임시 파일을 준비하지 못했습니다.".into());
    }
    let tmp = path.with_extension(format!("txt.{:032x}.tmp", u128::from_le_bytes(nonce)));
    let f = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .share_mode(0)
        .open(&tmp)
        .map_err(|e| e.to_string())?;
    let temp = &tmp;
    let result = (move || {
        let mut out = f;
        out.write_all(target)
            .and_then(|_| out.sync_all())
            .map_err(|e| e.to_string())?;
        drop(out);
        if load(path)? != before {
            return Err(
                "다른 프로그램이 config.txt를 편집했습니다. 변경하지 않았습니다.".to_string(),
            );
        }
        if unsafe {
            ReplaceFileW(
                wide(path).as_ptr(),
                wide(temp).as_ptr(),
                null(),
                0,
                null(),
                null(),
            )
        } == 0
        {
            return Err(io::Error::last_os_error().to_string());
        }
        Ok(())
    })();
    if result.is_err() && path.exists() {
        let _ = fs::remove_file(&tmp);
    }
    result
}
pub struct Profile<'a> {
    path: PathBuf,
    hashes: [[u8; 32]; 2],
    tails: [&'a [u8]; 2],
}
impl<'a> Profile<'a> {
    pub fn parse(path: PathBuf, mut data: &'a [u8]) -> Result<Self> {
        let bad = "앱의 보정 정보가 올바르지 않습니다.";
        let mut profile = Self {
            path,
            hashes: [[0; 32]; 2],
            tails: [&[]; 2],
        };
        for i in 0..2 {
            let (meta, rest) = data.split_at_checked(36).ok_or(bad)?;
            profile.hashes[i].copy_from_slice(&meta[..32]);
            let n = u32::from_le_bytes(meta[32..].try_into().unwrap()) as usize;
            let (tail, next) = rest.split_at_checked(n).ok_or(bad)?;
            if !tail.starts_with(b"\r\n") {
                return Err(bad.into());
            }
            profile.tails[i] = tail;
            data = next;
        }
        if !data.is_empty() || profile.hashes[0] == profile.hashes[1] {
            return Err(bad.into());
        }
        Ok(profile)
    }
    fn identify(&self, bytes: &[u8]) -> Result<usize> {
        let digest = hash(bytes)?;
        (0..2)
            .find(|&i| digest == self.hashes[i] && bytes.ends_with(self.tails[i]))
            .ok_or_else(|| "보정 계획과 config.txt가 다릅니다. 변경하지 않았습니다.".into())
    }
    pub fn read(&self, change: bool) -> Result<usize> {
        let before = load(&self.path)?;
        let current = self.identify(&before)?;
        if !change {
            return Ok(current);
        }
        let next = 1 - current;
        let mut target = before[..before.len() - self.tails[current].len()].to_vec();
        target.extend(self.tails[next]);
        if self.identify(&target)? != next {
            return Err("앱의 보정 정보가 올바르지 않습니다.".into());
        }
        replace(&self.path, &before, &target)?;
        if self.identify(&load(&self.path)?)? != next {
            return Err("저장한 뒤 다시 읽은 내용이 다릅니다. config.txt를 확인하세요.".into());
        }
        Ok(next)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_only() {
        let root = std::env::temp_dir().join(format!(
            "ErisProfile-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&root).unwrap();
        let path = root.join("config.txt");
        let prefix = b"\xef\xbb\xbf# Original\n\xff";
        let mut pack = vec![];
        let tail = [b"\r\n# Filter".as_slice(), b"\r\nFilter".as_slice()];
        for t in tail {
            pack.extend(hash(&[prefix.as_slice(), t].concat()).unwrap());
            pack.extend((t.len() as u32).to_le_bytes());
            pack.extend(t);
        }
        let p = Profile::parse(path.clone(), &pack).unwrap();
        let initial = [prefix.as_slice(), tail[1]].concat();
        fs::write(&path, &initial).unwrap();
        for n in [0, 1, 0] {
            assert_eq!(p.read(true), Ok(n));
            assert_eq!(
                fs::read(&path).unwrap(),
                [prefix.as_slice(), tail[n]].concat()
            );
        }
        let off = fs::read(&path).unwrap();
        let lock = fs::OpenOptions::new()
            .read(true)
            .share_mode(FILE_SHARE_READ)
            .open(&path)
            .unwrap();
        assert!(p.read(true).is_err());
        drop(lock);
        assert_eq!(fs::read(&path).unwrap(), off);
        assert_eq!(fs::read_dir(&root).unwrap().count(), 1);
        fs::write(&path, b"manual").unwrap();
        assert!(p.read(true).is_err());
        assert!(replace(&path, &off, &initial).is_err());
        assert_eq!(fs::read(&path).unwrap(), b"manual");
        assert!(Profile::parse(path.clone(), &pack[..35]).is_err());
        assert_eq!(fs::read_dir(&root).unwrap().count(), 1);
        fs::remove_file(path).unwrap();
        fs::remove_dir(root).unwrap();
    }
}

// Optional round-trip against a private build fixture. Never opens the live APO path for writing.
#[cfg(test)]
#[test]
#[ignore = "requires an exported plan fixture"]
fn plan_roundtrip() {
    let root = PathBuf::from(std::env::var_os("ERIS_FIXTURE").unwrap());
    let on = fs::read(root.join("on.bin")).unwrap();
    let off = fs::read(root.join("off.bin")).unwrap();
    let data = fs::read(root.join("profile.bin")).unwrap();
    let sandbox = root.join(format!("mock-{}", std::process::id()));
    fs::create_dir(&sandbox).unwrap();
    let path = sandbox.join("config.txt");
    fs::write(&path, &on).unwrap();
    let profile = Profile::parse(path.clone(), &data).unwrap();
    assert_eq!(profile.read(false), Ok(1));
    for (index, expected) in [(0, off), (1, on)] {
        assert_eq!(profile.read(true), Ok(index));
        assert_eq!(fs::read(&path).unwrap(), expected);
    }
    fs::remove_file(path).unwrap();
    fs::remove_dir(sandbox).unwrap();
}
