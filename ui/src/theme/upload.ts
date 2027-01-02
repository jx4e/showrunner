/** Checks and reads the font and logo files picked in the editor. */
const dataUrl = (file: File) => new Promise<string>((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result as string);
  reader.onerror = () => reject(new Error(`${file.name} can't be read.`));
  reader.readAsDataURL(file);
});

/** Only a browser can tell whether a file really works, and videos are drawn by one too. */
async function check(file: File, url: string, isLogo: boolean) {
  try {
    if (isLogo) {
      const image = new Image();
      image.src = url;
      await image.decode();
    } else await new FontFace('upload', await file.arrayBuffer()).load();
  } catch {
    throw new Error(`${file.name} can't be used: it is damaged, or isn't really ${isLogo ? 'an image' : 'a font'}.`);
  }
}

export async function readUpload(files: File[], isLogo: boolean, max: number) {
  if (files.reduce((sum, f) => sum + f.size, 0) > max) {
    throw new Error(`Too big: the most is ${max / 1e6} MB${files.length > 1 ? ' at once' : ''}.`);
  }
  return Promise.all(files.map(async (file) => {
    const url = await dataUrl(file);
    await check(file, url, isLogo);
    return { name: file.name, data: url.slice(url.indexOf(',') + 1) };
  }));
}
