/** Minimal deterministic ZIP writer for a fixed set of small OOXML parts.
 * STORE only, UTF-8 filenames, no ZIP64, no compression, no external dependencies.
 */
const MAX_BYTES = 4 * 1024 * 1024;
const encoder = new TextEncoder();
const crcTable = Uint32Array.from({ length: 256 }, (_, i) => {
  let crc = i;
  for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
  return crc >>> 0;
});

function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = (crc >>> 8) ^ crcTable[(crc ^ byte) & 255];
  return (crc ^ 0xffffffff) >>> 0;
}

export function storedZip(parts: Readonly<Record<string, string>>): Uint8Array<ArrayBuffer> {
  const entries = Object.entries(parts);
  if (!entries.length || entries.length > 16) throw new Error("Invalid document package.");
  let size = 22;
  const files = entries.map(([name, value]) => {
    if (!/^[A-Za-z0-9_.\[\]-]+(?:\/[A-Za-z0-9_.\[\]-]+)*$/.test(name) ||
        name.split("/").some(segment => segment === "." || segment === "..") || name.length > 128) {
      throw new Error("Invalid document part name.");
    }
    if (value.length > MAX_BYTES) throw new Error("Document exceeds the 4 MiB limit.");
    const filename = encoder.encode(name), data = encoder.encode(value);
    size += 30 + 46 + 2 * filename.length + data.length;
    if (size > MAX_BYTES) throw new Error("Document exceeds the 4 MiB limit.");
    return { filename, data, crc: crc32(data), offset: 0 };
  });
  const output = new Uint8Array(size);
  const view = new DataView(output.buffer);
  let pos = 0;
  const u16 = (n: number) => { view.setUint16(pos, n, true); pos += 2; };
  const u32 = (n: number) => { view.setUint32(pos, n, true); pos += 4; };
  const bytes = (data: Uint8Array) => { output.set(data, pos); pos += data.length; };
  // Fixed DOS date 1980-01-01, no local timestamps or personal metadata.
  for (const file of files) {
    file.offset = pos;
    u32(0x04034b50); u16(20); u16(0x0800); u16(0); u16(0); u16(33);
    u32(file.crc); u32(file.data.length); u32(file.data.length);
    u16(file.filename.length); u16(0); bytes(file.filename); bytes(file.data);
  }
  const centralStart = pos;
  for (const file of files) {
    u32(0x02014b50); u16(20); u16(20); u16(0x0800); u16(0); u16(0); u16(33);
    u32(file.crc); u32(file.data.length); u32(file.data.length);
    u16(file.filename.length); u16(0); u16(0); u16(0); u16(0); u32(0); u32(file.offset);
    bytes(file.filename);
  }
  const centralSize = pos - centralStart;
  u32(0x06054b50); u16(0); u16(0); u16(files.length); u16(files.length);
  u32(centralSize); u32(centralStart); u16(0);
  return output;
}
