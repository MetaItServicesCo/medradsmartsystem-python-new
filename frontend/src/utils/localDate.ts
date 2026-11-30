/**
 * A calendar date as YYYY-MM-DD in the viewer's own time zone.
 *
 * `toISOString().slice(0, 10)` gives the UTC date, which is tomorrow for a
 * viewer in Texas after 6 PM and yesterday for one in Pakistan before 5 AM;
 * a "today" or a month's last day built that way is a day off.
 */
export const localIsoDate = (value: Date = new Date()): string =>
  `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`
