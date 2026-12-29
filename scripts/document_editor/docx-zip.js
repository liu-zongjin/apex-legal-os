import {zipSync} from 'fflate';

export const storedBitmap=name=>/^\/?word\/media\/[^/]+\.(?:jpe?g|png|webp|gif|avif)$/i.test(name);

// Bitmap streams already carry a compressed payload. Store these parts as-is
// instead of deflating them again on the UI thread. The HTML projection also
// consumes the original parts map, so do not replace its byte arrays.
export function packDocx(parts){
  const files=Object.create(null);
  for(const name of Object.keys(parts)){
    const bytes=parts[name];
    files[name]=storedBitmap(name)
      ? [bytes,{level:0}] : bytes;
  }
  return zipSync(files,{level:3});
}
