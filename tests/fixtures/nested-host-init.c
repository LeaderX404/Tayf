#define _DEFAULT_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <sys/reboot.h>
#include <sys/wait.h>
#include <unistd.h>
static int run(char *const args[]) {
  pid_t pid=fork();
  if (pid<0) return 1;
  if (pid==0) { execv(args[0],args); perror("execv"); _exit(126); }
  int status=0;
  if (waitpid(pid,&status,0)<0) return 1;
  if (WIFSIGNALED(status)) {
    printf("NESTED_TEST_SIGNAL=%d\n",WTERMSIG(status)); return 1;
  }
  printf("NESTED_TEST_EXIT %s=%d\n",args[1],WEXITSTATUS(status));
  return WEXITSTATUS(status);
}
int main(void) {
  setvbuf(stdout,NULL,_IOLBF,0);
  puts("TAYF_NESTED_SOFTWARE_HOST_ONLY");
  char *probe[]={"/tayf","probe",NULL};
  char *smoke[]={"/tayf","smoke",NULL};
  char *boot[]={"/tayf","boot","/Image","/board.dtb","/guest-initramfs.cpio",NULL};
  int failed=run(probe) || run(smoke) || run(boot);
  printf("NESTED_SEQUENCE_%s\n",failed?"FAIL":"PASS");
  reboot(RB_POWER_OFF);
  return 1;
}
