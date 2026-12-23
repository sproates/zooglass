/** One monotonic alarm. A queued callback cannot fire after cancellation or replacement. */
export class Alarm {
  private cancelTimer?: () => void;

  cancel() {
    this.cancelTimer?.();
    this.cancelTimer = undefined;
  }

  at(deadline: number, action: () => void) {
    this.cancel();
    let timer: number;
    const cancel = () => clearTimeout(timer);
    const check = () => {
      if (this.cancelTimer !== cancel) {
        return;
      }
      const remaining = deadline - performance.now();
      if (remaining > 0) {
        timer = setTimeout(check, Math.ceil(remaining));
      } else {
        this.cancelTimer = undefined;
        action();
      }
    };
    this.cancelTimer = cancel;
    check();
  }
}
