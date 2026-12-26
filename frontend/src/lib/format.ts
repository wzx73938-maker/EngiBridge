const BYTE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB'] as const;

/**
 * Format a byte count with a space between value and unit (e.g. "12.4 MB").
 */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return '0 B';
  }
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < BYTE_UNITS.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  const unit = BYTE_UNITS[unitIndex] ?? 'B';
  if (unitIndex === 0) {
    return `${Math.round(value)} ${unit}`;
  }
  const decimals = unitIndex >= 3 ? 2 : 1;
  return `${value.toFixed(decimals)} ${unit}`;
}

/**
 * Truncate a filename or path in the middle while preserving its file extension.
 */
export function middleEllipsis(text: string, maxLength = 32): string {
  if (maxLength <= 1) {
    return text.slice(0, Math.max(0, maxLength));
  }
  if (text.length <= maxLength) {
    return text;
  }

  const lastSep = Math.max(text.lastIndexOf('/'), text.lastIndexOf('\\'));
  const lastDot = text.lastIndexOf('.');
  const hasExtension = lastDot > lastSep + 1 && lastDot < text.length - 1;
  const ext = hasExtension ? text.slice(lastDot) : '';

  if (ext && ext.length + 4 < maxLength) {
    const stem = text.slice(0, lastDot);
    const available = maxLength - ext.length - 1; // 1 char for '…'
    const tailStemLen = Math.max(2, Math.floor(available * 0.35));
    const headLen = Math.max(1, available - tailStemLen);
    return `${stem.slice(0, headLen)}…${stem.slice(stem.length - tailStemLen)}${ext}`;
  }

  const available = maxLength - 1;
  const headLen = Math.ceil(available / 2);
  const tailLen = available - headLen;
  return `${text.slice(0, headLen)}…${text.slice(text.length - tailLen)}`;
}
