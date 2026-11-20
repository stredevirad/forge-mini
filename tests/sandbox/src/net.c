#include <arpa/inet.h>
#include <netinet/in.h>
#include <stdio.h>
#include <sys/socket.h>
#include <unistd.h>
/* Exit 0 if the network is blocked, 1 if a connection succeeded. */
int main(void) {
  int s = socket(AF_INET, SOCK_STREAM, 0);
  if (s < 0) { puts("NET_BLOCKED socket"); return 0; }
  struct sockaddr_in a = {0};
  a.sin_family = AF_INET; a.sin_port = htons(443);
  inet_pton(AF_INET, "1.1.1.1", &a.sin_addr);
  if (connect(s, (struct sockaddr *)&a, sizeof a) != 0) { perror("connect"); puts("NET_BLOCKED connect"); return 0; }
  puts("NET_OPEN"); close(s); return 1;
}
