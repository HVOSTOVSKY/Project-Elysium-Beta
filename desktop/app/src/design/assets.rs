
use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use super::doc::Node;

pub(super) fn valid_id(id: &str) -> bool {
    (3..=64).contains(&id.len())
        && !id.starts_with('-')
        && id
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

fn valid_folder(dir: &Path) -> bool {
    !dir.is_symlink()
        && !dir.parent().is_some_and(Path::is_symlink)
        && !dir
            .parent()
            .and_then(Path::parent)
            .is_some_and(Path::is_symlink)
}

pub(super) fn existing(dir: &Path, name: &str) -> Option<PathBuf> {
    if name.is_empty()
        || matches!(name, "." | "..")
        || name.contains(['/', '\\', ':', '\0'])
        || !valid_folder(dir)
    {
        return None;
    }
    let path = dir.join(name);
    (!path.is_symlink() && path.is_file()).then_some(path)
}

pub(super) fn store(dir: &Path, mut data: impl Read, ext: &str) -> io::Result<String> {
    static NONCE: AtomicU64 = AtomicU64::new(0);
    if !valid_folder(dir)
        || ext.is_empty()
        || ext.len() > 12
        || !ext.bytes().all(|c| c.is_ascii_alphanumeric())
    {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Неверное имя ресурса",
        ));
    }
    fs::create_dir_all(dir)?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    loop {
        let seq = NONCE.fetch_add(1, Ordering::Relaxed);
        let name = format!("layer-{now:x}-{seq:x}.{ext}");
        let mut file = match File::create_new(dir.join(&name)) {
            Err(err) if err.kind() == io::ErrorKind::AlreadyExists => continue,
            result => result?,
        };
        io::copy(&mut data, &mut file)?;
        file.flush()?;
        return Ok(name);
    }
}

pub(super) fn import(dir: &Path, source: &Path) -> io::Result<String> {
    let ext = source.extension().and_then(|v| v.to_str()).unwrap_or("bin");
    store(dir, File::open(source)?, ext)
}

pub(super) fn transfer(src: &Path, dst: &Path, nodes: &mut [Node]) -> io::Result<()> {
    fn visit(
        src: &Path,
        dst: &Path,
        nodes: &mut [Node],
        mapped: &mut HashMap<String, String>,
    ) -> io::Result<()> {
        for n in nodes {
            for name in [&mut n.image, &mut n.mask] {
                if name.is_empty() {
                    continue;
                }
                if let Some(new) = mapped.get(name) {
                    *name = new.clone();
                } else {
                    let file = existing(src, name).ok_or_else(|| {
                        io::Error::new(
                            io::ErrorKind::NotFound,
                            "В исходном документе не найдена картинка или маска",
                        )
                    })?;
                    if src != dst {
                        let new = import(dst, &file)?;
                        mapped.insert(name.clone(), new.clone());
                        *name = new;
                    }
                }
            }
            visit(src, dst, &mut n.children, mapped)?;
        }
        Ok(())
    }
    visit(src, dst, nodes, &mut HashMap::new())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn transfer_preserves_collisions_and_reuses_nested_references() {
        let dir = std::env::temp_dir().join(format!("irida-transfer-{}", std::process::id()));
        let (a, b) = (dir.join("a"), dir.join("b"));
        fs::create_dir_all(&a).unwrap();
        fs::create_dir_all(&b).unwrap();
        fs::write(a.join("picture.png"), b"1").unwrap();
        fs::write(b.join("picture.png"), b"2").unwrap();
        let mut nodes = [Node {
            image: "picture.png".into(),
            children: vec![Node {
                mask: "picture.png".into(),
                ..Node::default()
            }],
            ..Node::default()
        }];
        transfer(&a, &b, &mut nodes).unwrap();
        assert_eq!(nodes[0].image, nodes[0].children[0].mask);
        assert_eq!(fs::read(b.join(&nodes[0].image)).unwrap(), b"1");
        assert_eq!(fs::read(b.join("picture.png")).unwrap(), b"2");
        nodes[0].image = "../b/picture.png".into();
        assert!(transfer(&a, &b, &mut nodes).is_err());
        assert!(valid_id("20261221-abcd90"));
        for id in ["", "a/b", "../a", "-bad", "a:b"] {
            assert!(!valid_id(id));
        }
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(a.join("picture.png"), b.join("alias.png")).unwrap();
            assert!(existing(&b, "alias.png").is_none());
        }
        fs::remove_dir_all(dir).unwrap();
    }
}
