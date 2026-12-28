//! Linux: keeps the window and the WebKitGTK processes off the network. WebKitGTK has no switches like WebView2's
//! (WEBVIEW_ARGS in lib.rs), so the kernel refuses IP sockets instead: a seccomp filter on the main thread, set before
//! GTK starts, is inherited by every thread and process started from it (WebKitNetworkProcess, WebKitWebProcess).
//! X11, Wayland and D-Bus use Unix sockets and keep working.
//!
//! The engine needs 127.0.0.1 (Ollama) and has its own guard (local_ocr/netguard.py). It is started from a thread made
//! before the filter, because a filter cannot be taken off again.

use std::io;
use std::process::{Child, Command};
use std::sync::mpsc::{channel, Sender};
use std::sync::OnceLock;
use std::thread;

/// Second layer: WebKit sends every http(s) and ws request to this address, where nothing listens.
pub const DEAD_PROXY: &str = "http://127.0.0.1:9";

type Request = (Command, Sender<io::Result<Child>>);
static LAUNCHER: OnceLock<Sender<Request>> = OnceLock::new();

/// Call first, on the main thread. Everything started from here on, except through `spawn`, has no IP sockets.
pub fn lock() -> io::Result<()> {
    let (tx, rx) = channel::<Request>();
    thread::spawn(move || {
        for (mut cmd, reply) in rx {
            let _ = reply.send(cmd.spawn());
        }
    });
    LAUNCHER.set(tx).map_err(|_| io::Error::other("already locked"))?;
    refuse_ip_sockets()
}

/// Start a process outside the lock.
pub fn spawn(mut cmd: Command) -> io::Result<Child> {
    let Some(launcher) = LAUNCHER.get() else { return cmd.spawn() }; // not locked: development, tests
    let (tx, rx) = channel();
    launcher.send((cmd, tx)).map_err(io::Error::other)?;
    rx.recv().map_err(io::Error::other)?
}

/// For this thread and all it starts: socket() works for AF_UNIX and AF_NETLINK (a query to this kernel) only.
/// io_uring is refused too, because it can open sockets without the socket() call.
fn refuse_ip_sockets() -> io::Result<()> {
    use libc::{BPF_ABS, BPF_JEQ, BPF_JGE, BPF_JMP, BPF_K, BPF_LD, BPF_RET, BPF_W};
    const AUDIT_ARCH_X86_64: u32 = 0xC000_003E;
    const X32_SYSCALLS: u32 = 0x4000_0000;
    // offsets in struct seccomp_data: the call number, the architecture, the low half of the first argument
    const NR: u32 = 0;
    const ARCH: u32 = 4;
    const ARG0: u32 = 16;
    let load = |at| libc::sock_filter { code: (BPF_LD | BPF_W | BPF_ABS) as u16, jt: 0, jf: 0, k: at };
    let jump = |test: u32, k, jt, jf| libc::sock_filter { code: (BPF_JMP | test | BPF_K) as u16, jt, jf, k };
    let ret = |k| libc::sock_filter { code: (BPF_RET | BPF_K) as u16, jt: 0, jf: 0, k };
    // jt / jf = how many lines to skip when the test is true / false
    let mut filter = [
        load(ARCH),
        jump(BPF_JEQ, AUDIT_ARCH_X86_64, 0, 9),
        load(NR),
        jump(BPF_JGE, X32_SYSCALLS, 7, 0),
        jump(BPF_JEQ, libc::SYS_io_uring_setup as u32, 6, 0),
        jump(BPF_JEQ, libc::SYS_socket as u32, 1, 0),
        ret(libc::SECCOMP_RET_ALLOW),
        load(ARG0),
        jump(BPF_JEQ, libc::AF_UNIX as u32, 1, 0),
        jump(BPF_JEQ, libc::AF_NETLINK as u32, 0, 1),
        ret(libc::SECCOMP_RET_ALLOW),
        ret(libc::SECCOMP_RET_ERRNO | libc::EACCES as u32),
    ];
    let program = libc::sock_fprog { len: filter.len() as u16, filter: filter.as_mut_ptr() };
    // SAFETY: `program` points to `filter`, which lives until both calls have returned; the kernel copies it.
    unsafe {
        if libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0
            || libc::prctl(libc::PR_SET_SECCOMP, libc::SECCOMP_MODE_FILTER, &program) != 0
        {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::{TcpListener, TcpStream, UdpSocket};
    use std::os::unix::net::UnixStream;

    /// bash opens a TCP connection; exit code 0 = connected
    fn connect_from_bash(port: u16) -> Command {
        let mut c = Command::new("bash");
        c.args(["-c", &format!("exec 3<>/dev/tcp/127.0.0.1/{port}")]);
        c
    }

    #[test]
    fn locked_thread_and_its_children_have_no_ip_sockets_but_the_engine_does() {
        let server = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = server.local_addr().unwrap();
        assert!(connect_from_bash(addr.port()).status().unwrap().success()); // works before
        thread::spawn(move || {
            lock().unwrap();
            let refused = |e: io::Error| assert_eq!(e.raw_os_error(), Some(libc::EACCES));
            refused(TcpStream::connect(addr).unwrap_err());
            refused(TcpListener::bind("[::1]:0").unwrap_err());
            refused(UdpSocket::bind("127.0.0.1:0").unwrap_err());
            thread::spawn(move || refused(TcpStream::connect(addr).unwrap_err())).join().unwrap();
            assert!(!connect_from_bash(addr.port()).status().unwrap().success());
            UnixStream::pair().unwrap();
            assert!(UnixStream::connect("/nonexistent").unwrap_err().kind() == io::ErrorKind::NotFound);
            assert!(spawn(connect_from_bash(addr.port())).unwrap().wait().unwrap().success());
        })
        .join()
        .unwrap();
    }
}
