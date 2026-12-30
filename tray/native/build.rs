// SPDX-License-Identifier: MPL-2.0
fn main() {
    println!("cargo:rerun-if-env-changed=ERIS_RES");
    if let Ok(path) = std::env::var("ERIS_RES") {
        println!("cargo:rerun-if-changed={path}");
        println!("cargo:rustc-link-arg={path}");
    }
}
