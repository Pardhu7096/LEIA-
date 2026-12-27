export const photoLimit = 5 * 1024 * 1024;
export const panoramaLimit = 12 * 1024 * 1024;

type Source = {
  width: number;
  height: number;
  fileName?: string | null;
  mimeType?: string | null;
  uri: string;
};
type Reader = { size: number; arrayBuffer(): Promise<ArrayBuffer> };
type Encode = (dimensions: { width: number } | { height: number }, quality: number) => Promise<ArrayBuffer | null>;

export async function preparePhoto(asset: Source, file: Reader, panorama: boolean, encode: Encode) {
  const { width, height } = asset;
  const uriHint = asset.uri.startsWith("data:") ? asset.uri.slice(5, 32).split(/[;,]/)[0]
    : asset.uri.split(/[?#]/)[0].slice(-12);
  const hint = [asset.mimeType, asset.fileName, uriHint].join(" ");
  const heic = /[/.]hei[cf](?:-sequence)?\b/i.test(hint);
  const webp = /[/.]webp\b/i.test(hint);
  const pixels = width * height;
  const limit = panorama ? panoramaLimit : photoLimit;
  if (panorama && heic) throw new Error("Save the 360° photo as a 2:1 JPEG first.");
  if (/[/.](gif|svg|bmp|tiff?)\b/i.test(hint)) throw new Error("Choose a JPEG, PNG or WebP photo.");
  if (!(file.size > 0)) throw new Error("Cannot read this file. Download it to the phone and retry.");
  if (file.size <= limit && (panorama || (!heic && pixels > 0 && pixels <= (webp ? 17 : 34) * 1e6))) {
    const bytes = await file.arrayBuffer();
    if (!bytes.byteLength) throw new Error("Empty photo. Choose another file.");
    if (bytes.byteLength <= limit) return bytes;
  }
  if (panorama) throw new Error("Choose a 2:1 panorama up to 12 MB.");
  if (!(width > 0 && height > 0)) throw new Error("Cannot read photo dimensions. Export as JPEG and retry.");
  for (const [edge, quality] of [[2048, 0.86], [1600, 0.76], [1280, 0.62]] as const) {
    const dimensions = width >= height ? { width: Math.min(width, edge) } : { height: Math.min(height, edge) };
    try {
      const bytes = await encode(dimensions, quality);
      if (bytes && bytes.byteLength > 0 && bytes.byteLength <= photoLimit) return bytes;
    } catch {
      throw new Error(heic ? "Cannot convert HEIC on this device. Export as JPEG and retry."
        : "Cannot resize this photo. Try a smaller JPEG.");
    }
  }
  throw new Error("Photo still exceeds 5 MB. Try a smaller JPEG.");
}

export async function uploadBatch<T>(
  assets: T[], prepare: (asset: T) => Promise<ArrayBuffer>,
  send: (bytes: ArrayBuffer) => Promise<void>, progress: (message: string) => void,
  describe: (error: unknown) => string,
) {
  let saved = 0;
  const errors: string[] = [];
  for (const [index, asset] of assets.entries()) {
    const label = "photo " + (index + 1) + " of " + assets.length;
    progress("Preparing " + label + "…");
    let bytes: ArrayBuffer;
    try {
      bytes = await prepare(asset);
    } catch (cause) {
      errors.push("Skipped " + label + ". " + describe(cause));
      continue;
    }
    progress("Uploading " + label + "…");
    try {
      await send(bytes);
      saved++;
    } catch (cause) {
      // The request may have succeeded before the response was lost.
      errors.push("Stopped at " + label + ". " + describe(cause) + " Refresh the gallery before retrying unsaved photos.");
      break;
    }
  }
  return { saved, errors };
}
