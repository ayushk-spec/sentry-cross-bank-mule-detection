function texture(width: number, height: number, draw: (context: CanvasRenderingContext2D) => void) {
  const canvas = document.createElement('canvas');
  canvas.width = width * 2;
  canvas.height = height * 2;
  const context = canvas.getContext('2d');
  if (!context) return 'none';
  context.scale(2, 2);
  draw(context);
  return canvas.toDataURL();
}

export function accountArtwork(width: number, height: number, bank: string, accountId: string, amount: string, tone: string, selected: boolean) {
  return texture(width, height, (ctx) => {
    const text = selected ? '#101010' : '#f7f7f7';
    const muted = selected ? '#3b3b3b' : '#aaa';
    const top = (height - 46) / 2;
    ctx.fillStyle = tone;
    ctx.beginPath();
    ctx.arc(width - 12, top + 9, 3.1, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = '12px Geist Variable, sans-serif';
    ctx.fillStyle = muted;
    ctx.fillText(bank, 11, top + 13, width - 33);
    ctx.font = '13px IBM Plex Mono, monospace';
    ctx.fillStyle = text;
    ctx.fillText(accountId, 11, top + 27, width - 21);
    ctx.font = '650 14px Geist Variable, sans-serif';
    ctx.fillText(amount, 11, top + 42, width - 21);
  });
}
