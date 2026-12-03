// Turn the typed transcript into the backend's source_segments: one segment per
// non-empty line, with ids s1, s2, ... (the backend checks the segments themselves).

export const MAX_SEGMENTS = 200;
export const MAX_SEGMENT_CHARACTERS = 20_000;

export function toSourceSegments(transcript) {
  return transcript
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((text, index) => ({ id: `s${index + 1}`, text }));
}

// Returns an error message, or null when the segments can be sent.
export function checkSourceSegments(segments) {
  if (segments.length === 0) return "Enter the consultation transcript first.";
  if (segments.length > MAX_SEGMENTS) {
    return `The transcript has more than ${MAX_SEGMENTS} lines. Combine some lines.`;
  }
  if (segments.some((s) => s.text.length > MAX_SEGMENT_CHARACTERS)) {
    return `A transcript line is longer than ${MAX_SEGMENT_CHARACTERS} characters.`;
  }
  return null;
}

// The first segment that contains the quote exactly, or null.
export function findSegmentWithQuote(segments, quote) {
  return segments.find((segment) => segment.text.includes(quote)) ?? null;
}
