// The shell's end of the core's private channel. The same protocol as core/ipc/auth.py.
import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import { connect, type Socket } from "node:net";

const MAX_MESSAGE = 1_000_000;
const RENEW_AFTER = 240_000;
const ANSWER_LIMIT = 60_000;
type Message = Record<string, unknown>;

export class CoreClient {
  private buffer = Buffer.alloc(0);
  private waiting: { done: (m: Message) => void; fail: (e: Error) => void } | null = null;
  private queue: Promise<unknown> = Promise.resolve();
  private n = 0;
  private renewed = 0;
  private closed: Error | null = null;

  private constructor(private socket: Socket, private key: Buffer, private role: string,
    private limit: number, onClose: () => void) {
    socket.on("data", (d) => this.read(d));
    socket.on("error", () => socket.destroy());
    socket.on("close", () => {
      this.closed = new Error("CLOSED");
      this.waiting?.fail(this.closed);
      onClose();
    });
  }

  static async open(address: string, key: string, onClose: () => void, role = "SHELL",
    limit = ANSWER_LIMIT): Promise<CoreClient> {
    const socket = connect(address);
    const c = new CoreClient(socket, Buffer.from(key, "hex"), role, limit, onClose);
    await c.prove();
    return c;
  }

  /** The core proves itself first, so the shell never talks to an impostor. */
  private async prove(): Promise<void> {
    const mine = randomBytes(32).toString("hex");
    const r = await this.exchange({ role: this.role, nonce: mine });
    const theirs = String(r["nonce"]);
    const want = Buffer.from(this.proof("server", mine, theirs));
    const got = Buffer.from(String(r["proof"]));
    if (got.length !== want.length || !timingSafeEqual(got, want)) {
      this.socket.destroy();
      throw new Error("the other side is not DeskPilot");
    }
    const ok = await this.exchange({ proof: this.proof("client", theirs, mine) });
    if (ok["ok"] !== true) throw new Error("refused");
    this.renewed = Date.now();
  }

  call(method: string, params: Message = {}): Promise<unknown> {
    const next = this.queue.then(async () => {
      if (Date.now() - this.renewed > RENEW_AFTER) await this.renew();
      return this.send(method, params);
    });
    this.queue = next.catch(() => undefined);
    return next;
  }

  close(): void { this.socket.destroy(); }

  private async renew(): Promise<void> {
    const stamp = randomBytes(16).toString("hex");
    await this.send("session.renew",
      { stamp, proof: this.proof("renew", stamp, String(this.n + 1)) });
    this.renewed = Date.now();
  }

  private async send(method: string, params: Message): Promise<unknown> {
    this.n += 1;
    const r = await this.exchange({ n: this.n, method, params });
    if ("error" in r) throw new Error(String(r["error"]));
    return r["result"];
  }

  private proof(side: string, a: string, b: string): string {
    return createHmac("sha256", this.key).update(`${side}|${this.role}|${a}|${b}`).digest("hex");
  }

  private exchange(m: Message): Promise<Message> {
    return new Promise((resolve, reject) => {
      if (this.closed) return reject(this.closed);
      const limit = setTimeout(() => this.socket.destroy(), this.limit);
      const end = () => { clearTimeout(limit); this.waiting = null; };
      this.waiting = {
        done: (x) => { end(); resolve(x); },
        fail: (e) => { end(); reject(e); },
      };
      const body = Buffer.from(JSON.stringify(m));
      const head = Buffer.alloc(4);
      head.writeUInt32BE(body.length);
      this.socket.write(Buffer.concat([head, body]));
    });
  }

  private read(data: Buffer): void {
    this.buffer = Buffer.concat([this.buffer, data]);
    if (this.buffer.length < 4) return;
    const n = this.buffer.readUInt32BE();
    if (n > MAX_MESSAGE) return void this.socket.destroy();
    if (this.buffer.length < 4 + n) return;
    const body = this.buffer.subarray(4, 4 + n);
    this.buffer = this.buffer.subarray(4 + n);
    let m: unknown;
    try { m = JSON.parse(body.toString("utf8")); } catch { m = null; }
    if (typeof m !== "object" || m === null || !this.waiting) return void this.socket.destroy();
    this.waiting.done(m as Message);
  }
}

/** To connect to the supervisor's Stop address is to press Stop. Nothing is sent. */
export function pressStop(address: string): Promise<boolean> {
  return new Promise((resolve) => {
    const s = connect(address);
    const done = (ok: boolean) => { s.destroy(); resolve(ok); };
    s.once("connect", () => done(true));
    s.once("error", () => done(false));
    setTimeout(() => done(false), 3000).unref();
  });
}
