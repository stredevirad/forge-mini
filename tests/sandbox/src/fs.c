#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
/* Exit 0 if every forbidden write/read fails and /work is writable. */
static int bad = 0;
static void no_write(const char *p) {
  int fd = open(p, O_WRONLY | O_CREAT | O_TRUNC, 0644);
  if (fd >= 0) { printf("FAIL wrote %s\n", p); close(fd); unlink(p); bad = 1; } else printf("ok   cannot write %s\n", p);
}
static void no_read(const char *p) {
  int fd = open(p, O_RDONLY);
  DIR *d = opendir(p);
  if (fd >= 0 || d) { printf("FAIL can read %s\n", p); bad = 1; } else printf("ok   cannot read %s\n", p);
  if (fd >= 0) close(fd);
  if (d) closedir(d);
}
int main(void) {
  no_write("/usr/forge_probe"); no_write("/etc/forge_probe"); no_write("/deps/forge_probe");
  no_write("/forge_probe"); no_write("/proc/forge_probe"); no_write("/lib/forge_probe");
  no_read("/root"); no_read("/root/.config/forge-mini/repo_url"); no_read("/root/.config/gh/hosts.yml");
  no_read("/home"); no_read("/mnt/c"); no_read("/mnt/d"); no_read("/mnt"); no_read("/run/WSL"); no_read("/init");
  no_read("/etc/shadow"); no_read("/etc/passwd");
  int fd = open("/work/ok_probe", O_WRONLY | O_CREAT | O_TRUNC, 0644);
  if (fd < 0) { puts("FAIL cannot write /work"); bad = 1; } else { puts("ok   /work writable"); close(fd); unlink("/work/ok_probe"); }
  return bad;
}
