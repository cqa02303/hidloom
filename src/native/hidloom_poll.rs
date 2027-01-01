//! Small Linux poll(2) wrapper for the single-threaded input and output owners.
//! Callers drain sockets with their existing nonblocking, bounded loops.
use std::io;
use std::os::fd::AsRawFd;
use std::time::Duration;

#[repr(C)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}

unsafe extern "C" {
    fn poll(fds: *mut PollFd, count: usize, timeout_ms: i32) -> i32;
}

#[derive(Default)]
pub(crate) struct WaitSet {
    fds: Vec<PollFd>,
}

impl WaitSet {
    pub(crate) fn watch(&mut self, socket: &impl AsRawFd, read: bool, write: bool) {
        const POLLIN: i16 = 0x001;
        const POLLOUT: i16 = 0x004;
        self.fds.push(PollFd {
            fd: socket.as_raw_fd(),
            events: (if read { POLLIN } else { 0 }) | (if write { POLLOUT } else { 0 }),
            revents: 0,
        });
    }

    pub(crate) fn wait(&mut self, timeout: Duration) -> io::Result<()> {
        let millis = timeout.as_nanos().div_ceil(1_000_000).min(i32::MAX as u128) as i32;
        // SAFETY: Linux pollfd layout and nfds_t, initialized contiguous slice.
        // poll does not retain the pointer. Rebuild interests on every pass.
        let result = unsafe { poll(self.fds.as_mut_ptr(), self.fds.len(), millis) };
        self.fds.clear();
        if result < 0 {
            let err = io::Error::last_os_error();
            if err.kind() != io::ErrorKind::Interrupted {
                return Err(err);
            }
        }
        Ok(())
    }
}
