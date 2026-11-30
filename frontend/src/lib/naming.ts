/** Preview of the library names the backend gives a story (pipeline/library.py, spec §2). */

function ascii(title: string) {
  return title.replace(/đ/g, "d").replace(/Đ/g, "D").normalize("NFD").replace(/\p{M}/gu, "");
}

export function storySlug(title: string) {
  const slug = ascii(title).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return slug.slice(0, 80).replace(/_+$/, "") || "truyen";
}

export function abbreviation(title: string) {
  const words = ascii(title).match(/[A-Za-z]+|[0-9]+/g) ?? [];
  const value = words.map(word => (/^[0-9]/.test(word) ? word : word[0].toUpperCase())).join("");
  return value.slice(0, 40) || "TRUYEN";
}

export function chapterRange(first: number, last: number) {
  const width = Math.max(2, String(last).length, String(first).length);
  return `${String(first).padStart(width, "0")}-${String(last).padStart(width, "0")}`;
}

export const sessionName = (title: string, first: number, last: number) => abbreviation(title) + chapterRange(first, last);

export function sessionFolder(library: string, title: string, first: number, last: number) {
  return `${library.replace(/\/+$/, "")}/${storySlug(title)}/${sessionName(title, first, last)}`;
}
