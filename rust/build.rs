//! Select chained fixups for the Apple Silicon extension.

fn main() {
    // The macOS 27 linker can misalign the LINKEDIT string table with lazy binding.
    if std::env::var("TARGET").as_deref() == Ok("aarch64-apple-darwin") {
        println!("cargo::rustc-link-arg-cdylib=-Wl,-fixup_chains");
    }
}
