import QRCode from "qrcode";

const QUIET_ZONE_MODULES = 4;

export interface QrSvgModel {
  size: number;
  path: string;
}

export function buildQrSvgModel(value: string): QrSvgModel {
  const qr = QRCode.create(value, { errorCorrectionLevel: "M" });
  const moduleCount = qr.modules.size;
  const size = moduleCount + QUIET_ZONE_MODULES * 2;
  const segments: string[] = [];
  for (let row = 0; row < moduleCount; row += 1) {
    for (let col = 0; col < moduleCount; col += 1) {
      if (qr.modules.get(row, col)) {
        segments.push(
          `M${col + QUIET_ZONE_MODULES} ${row + QUIET_ZONE_MODULES}h1v1h-1z`
        );
      }
    }
  }
  return { size, path: segments.join("") };
}

export function parsePairingQrValue(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;

  if (/^\d{6}$/.test(trimmed)) {
    return trimmed;
  }

  if (trimmed.startsWith("{")) {
    try {
      const parsed: unknown = JSON.parse(trimmed);
      if (parsed && typeof parsed === "object" && "pin" in parsed) {
        const pin = (parsed as { pin?: unknown }).pin;
        if (typeof pin === "string" && /^\d{6}$/.test(pin)) {
          return pin;
        }
      }
      return null;
    } catch {
      // Not valid JSON; fall through to URL/hash parsing.
    }
  }

  const hashMatch = trimmed.match(/#pair=(\d{6})(?:&|$)/);
  if (hashMatch) {
    return hashMatch[1] ?? null;
  }

  return null;
}
