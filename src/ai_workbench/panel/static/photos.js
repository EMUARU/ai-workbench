// Photos and other files on the phone: photos are made smaller, all are kept until they have
// arrived, and a few photos after that to look at. A File is some other file, a plain Blob a
// photo. They live in the browser's cache storage, because the store for words is small.

const KEPT = "panel-photos";
const SHARED = "panel-shared"; // sw.js puts here what another app shared
const EDGE = 2000; // pixels: more than vision models look at
const MOST = 1_500_000; // bytes, under MAX_PHOTO in chat.py
const MAX_FILE = 10_000_000; // bytes, as in chat.py
const RECENT = 24; // messages whose photos stay to look at

export function makePhotos() {
  const memory = new Map(); // id -> blobs, where the phone does not store
  const urls = new Map(); // id -> addresses for <img>
  let last = Promise.resolve(); // writes go one after another: a slow one never undoes a newer
  const inOrder = (act) => (last = last.then(act, act));
  const at = (id, n) => `photo/${id}/${n}`;
  const idOf = (request) => new URL(request.url).pathname.split("/").at(-2);

  const NAME = "X-Name";
  const pack = (b) => new Response(b, b instanceof File ? { headers: { [NAME]: encodeURIComponent(b.name) } } : undefined);
  const unpack = async (r) => {
    const name = r.headers.get(NAME);
    return name === null ? r.blob() : new File([await r.blob()], decodeURIComponent(name));
  };

  /** Keeps ``blobs`` under ``id``. False: only this open page has them. */
  async function put(id, blobs) {
    memory.set(id, blobs);
    return inOrder(async () => {
      try {
        const c = await caches.open(KEPT);
        await clear(c, id);
        await Promise.all(blobs.map((b, n) => c.put(at(id, n), pack(b))));
        return true;
      } catch {
        return false;
      }
    });
  }
  const clear = async (c, id) => Promise.all((await c.keys()).filter((r) => idOf(r) === id).map((r) => c.delete(r)));

  async function get(id) {
    if (memory.has(id)) return memory.get(id);
    try {
      const c = await caches.open(KEPT);
      const found = (await c.keys()).filter((r) => idOf(r) === id);
      return await Promise.all(found.map(async (r) => unpack(await c.match(r))));
    } catch {
      return [];
    }
  }

  async function drop(id) {
    memory.delete(id);
    for (const u of urls.get(id) ?? []) URL.revokeObjectURL(u);
    urls.delete(id);
    return inOrder(async () => {
      try {
        await clear(await caches.open(KEPT), id);
      } catch {
        /* nothing was stored */
      }
    });
  }

  /** Forgets what is not needed any more: files that have arrived, which may be large, and
   *  photos that are not among the newest. */
  async function tidy(needed) {
    try {
      const c = await caches.open(KEPT);
      const all = await c.keys();
      const ids = [...new Set(all.map(idOf))]; // oldest first
      const keep = needed();
      for (const r of all) if (!keep.has(idOf(r)) && (await c.match(r))?.headers.has(NAME)) await c.delete(r);
      for (const id of memory.keys()) if (!keep.has(id)) memory.delete(id); // still in the storage, or too much to hold
      const spare = ids.filter((id) => !keep.has(id));
      for (const id of spare.slice(0, Math.max(0, spare.length - RECENT))) await drop(id);
    } catch {
      /* nothing was stored */
    }
  }

  async function forget() {
    for (const id of [...urls.keys()]) for (const u of urls.get(id)) URL.revokeObjectURL(u);
    urls.clear();
    memory.clear();
    await inOrder(async () => {
      try {
        await Promise.all([caches.delete(KEPT), caches.delete(SHARED)]);
      } catch {
        /* nothing was stored */
      }
    });
  }

  /** Addresses of the photos under ``id``, for <img>. */
  async function addresses(id) {
    if (!urls.has(id)) {
      const made = (await get(id)).filter((b) => !(b instanceof File)).map((b) => URL.createObjectURL(b));
      if (urls.has(id)) made.forEach((u) => URL.revokeObjectURL(u)); // asked twice at once
      else if (made.length) urls.set(id, made);
    }
    return urls.get(id) ?? [];
  }

  /** Gives everything other apps shared, one { text, files } after another, to ``take``
   *  (null: it cannot be read).
   *  Each is thrown away only after that, so a page that closes half-way finds it again.
   *  One open copy does this; what arrives meanwhile is taken in the same go. */
  const shared = (take) => navigator.locks?.request(SHARED, { ifAvailable: true }, async (lock) => {
    try {
      if (!lock || !(await caches.has(SHARED))) return;
      const c = await caches.open(SHARED);
      for (let next; (next = (await c.keys())[0]); await c.delete(next)) {
        const form = await (await c.match(next)).formData().catch(() => null);
        if (!form) {
          await take(null);
          continue;
        }
        const said = ["title", "text", "url"].map((k) => String(form.get(k) ?? "").trim()).filter(Boolean);
        const text = said.filter((s, i) => !said.some((o, j) => j !== i && o.includes(s) && (o !== s || j < i))).join("\n");
        await take({ text, files: form.getAll("photos").filter((f) => f instanceof Blob && f.size) });
      }
    } catch {
      /* the phone does not store, or it was cleared meanwhile */
    }
  });

  return { put, get, drop, tidy, forget, addresses, shared };
}

/** Any picture this phone can open -> a JPEG of a sensible size, without place and time.
 *  Throws when it is not a picture. */
export async function shrink(file) {
  const picture = await createImageBitmap(file, { imageOrientation: "from-image" });
  try {
    let scale = Math.min(1, EDGE / Math.max(picture.width, picture.height));
    for (let quality = 0.86; ; quality -= 0.12) {
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(picture.width * scale));
      canvas.height = Math.max(1, Math.round(picture.height * scale));
      const pen = canvas.getContext("2d");
      pen.fillStyle = "#fff"; // JPEG has no transparency
      pen.fillRect(0, 0, canvas.width, canvas.height);
      pen.drawImage(picture, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise((r) => canvas.toBlob(r, "image/jpeg", Math.max(quality, 0.5)));
      if (!blob) throw new Error("no picture");
      if (blob.size <= MOST) return blob;
      scale *= 0.8;
    }
  } finally {
    picture.close();
  }
}

/** Any other file, copied: what the picker gives may be gone from the phone a minute later. */
export async function copyOf(file) {
  if (!file.size || file.size > MAX_FILE) throw new Error("size");
  return new File([await file.arrayBuffer()], file.name || "檔案");
}

export async function base64(blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(text);
}
