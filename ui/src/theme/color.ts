/** [red, green, blue, alpha] of a computed color. */
export function rgba(color: string): [number, number, number, number] {
  const m = color.match(/^rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)$/);
  if (m) return [+m[1]!, +m[2]!, +m[3]!, m[4] === undefined ? 1 : +m[4]];
  const canvas = document.createElement('canvas');  // oklch() and friends
  canvas.width = canvas.height = 1;
  const ctx = canvas.getContext('2d')!;
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
  return [r!, g!, b!, a! / 255];
}

export const hex = (color: string) =>
  '#' + rgba(color).slice(0, 3).map((n) => n.toString(16).padStart(2, '0')).join('');

export function withAlpha(hexColor: string, alpha: number): string {
  const n = parseInt(hexColor.slice(1), 16);
  return alpha >= 1 ? hexColor : `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${+alpha.toFixed(2)})`;
}

/** Parses only the kind of gradient the controls can make; null for anything fancier. */
export function parseGradient(image: string): { angle: number; from: string; to: string } | null {
  const color = '((?:rgba?|color|oklch|oklab|lab|lch)\\([^()]*\\))';
  const m = image.match(new RegExp(`^linear-gradient\\((?:([\\d.]+)deg, )?${color}(?: 0%)?, ${color}(?: 100%)?\\)$`));
  return m && { angle: m[1] === undefined ? 180 : +m[1], from: m[2]!, to: m[3]! };
}
