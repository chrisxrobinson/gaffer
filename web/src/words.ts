export const million = (tenths: number) => `£${(tenths / 10).toFixed(1)}m`;
export const sentence = (text: string) => text[0]!.toUpperCase() + text.slice(1);
export const list = (items: string[]) => new Intl.ListFormat("en-GB").format(items);
/** "Saturday at 11:00", or with the date if that is more than six days away. */
export const when = (iso: string) => {
  const date = new Date(iso);
  const near = Math.abs(date.getTime() - Date.now()) < 6 * 24 * 60 * 60_000;
  const day = date.toLocaleDateString("en-GB", { weekday: "long", ...(!near && { day: "numeric", month: "long" }) });
  return `${day} at ${date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
};
export const duration = (seconds: number) => (seconds < 60 ? `${seconds} seconds` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`);
