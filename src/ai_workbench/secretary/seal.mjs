// AES-256-GCM with Node's own crypto: Python has none built in, and OpenClaw brings Node.
// One JSON request on stdin, so the key is never on a command line. See memory_backup.py.
import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";

const { action, key, head, data } = JSON.parse(readFileSync(0, "utf8"));
const secret = Buffer.from(key, "hex");
const input = Buffer.from(data, "base64");
let output;
if (action === "seal") {
  const iv = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", secret, iv).setAAD(Buffer.from(head));
  const body = Buffer.concat([cipher.update(input), cipher.final()]);
  output = Buffer.concat([iv, cipher.getAuthTag(), body]);
} else {
  const cipher = createDecipheriv("aes-256-gcm", secret, input.subarray(0, 12), {
    authTagLength: 16,
  });
  cipher.setAAD(Buffer.from(head)).setAuthTag(input.subarray(12, 28));
  output = Buffer.concat([cipher.update(input.subarray(28)), cipher.final()]);
}
process.stdout.write(output.toString("base64"));
