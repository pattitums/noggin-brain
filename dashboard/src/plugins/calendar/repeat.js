// The form's Repeat choices as iCal rules (RRULE), which is what the backend keeps
// (backend/app/plugins/calendar/repeats.py). "custom" is plain words, read by the backend.

const DAYS = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];
const NTH = ["", "first", "second", "third", "fourth"];

// The choices for an event on day `d`: [id, label, rule].
export function repeatChoices(d) {
  const code = DAYS[d.getDay()];
  const day = d.toLocaleDateString(undefined, { weekday: "long" });
  const nth = Math.ceil(d.getDate() / 7);
  const lastOf = d.getDate() + 7 > new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
  const out = [
    ["none", "Doesn't repeat", ""],
    ["daily", "Every day", "FREQ=DAILY"],
    ["weekdays", "Every weekday (Mon to Fri)", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"],
    ["weekly", `Every week on ${day}`, `FREQ=WEEKLY;BYDAY=${code}`],
    ["biweekly", `Every 2 weeks on ${day}`, `FREQ=WEEKLY;INTERVAL=2;BYDAY=${code}`],
    ["monthly", `Every month on day ${d.getDate()}`, `FREQ=MONTHLY;BYMONTHDAY=${d.getDate()}`],
  ];
  if (nth <= 4) out.push(["nth", `Every month on the ${NTH[nth]} ${day}`, `FREQ=MONTHLY;BYDAY=${nth}${code}`]);
  if (lastOf) out.push(["last", `Every month on the last ${day}`, `FREQ=MONTHLY;BYDAY=-1${code}`]);
  out.push(["yearly", `Every year on ${d.toLocaleDateString(undefined, { month: "long", day: "numeric" })}`, "FREQ=YEARLY"]);
  out.push(["custom", "Custom…", null]);
  return out;
}

// An event's rule as form fields: { every, words, ends: "never"|"on"|"after", until, count }.
export function readRepeat(rule, text, d) {
  const none = { every: "none", words: "", ends: "never", until: "", count: "10" };
  if (!rule) return none;
  const parts = rule.split(";");
  const until = parts.find((p) => p.startsWith("UNTIL="))?.slice(6);
  const count = parts.find((p) => p.startsWith("COUNT="))?.slice(6);
  const base = parts.filter((p) => !/^(UNTIL|COUNT)=/.test(p)).join(";");
  const known = repeatChoices(d).find(([, , r]) => r === base);
  return {
    every: known ? known[0] : "custom",
    words: known ? "" : (text || "").replace(/ (until \S+|for \d+ times)$/, ""),
    ends: until ? "on" : count ? "after" : "never",
    until: until ? `${until.slice(0, 4)}-${until.slice(4, 6)}-${until.slice(6, 8)}` : "",
    count: count || "10",
  };
}

// The form fields as what the backend takes: a rule, plain words, or "none".
export function writeRepeat(f, d) {
  if (f.every === "none") return "none";
  const on = f.ends === "on" && f.until, after = f.ends === "after" && +f.count > 0;
  if (f.every === "custom") return f.words.trim() + (on ? ` until ${f.until}` : after ? ` for ${f.count} times` : "");
  const rule = repeatChoices(d).find(([id]) => id === f.every)?.[2]
    // The day moved off the choice (a fifth Friday has no "first to fourth"): the last one of the month.
    || `FREQ=MONTHLY;BYDAY=-1${DAYS[d.getDay()]}`;
  return rule + (on ? `;UNTIL=${f.until.replaceAll("-", "")}` : after ? `;COUNT=${f.count}` : "");
}

// Reminder choices in minutes. All-day reminders count back from 9:00 on the day.
export const REMINDERS = [["", "Usual reminder"], [-1, "None"], [0, "When it starts"], [5, "5 minutes before"], [10, "10 minutes before"],
  [30, "30 minutes before"], [60, "1 hour before"], [120, "2 hours before"], [1440, "1 day before"], [10080, "1 week before"]];
export const ALL_DAY_REMINDERS = [["", "None"], [0, "On the day, 9:00"], [1440, "1 day before, 9:00"], [2880, "2 days before, 9:00"],
  [10080, "1 week before, 9:00"]];

// The choices, with the event's own value added when it isn't one of them.
export function reminderChoices(allDay, value) {
  const list = allDay ? ALL_DAY_REMINDERS : REMINDERS;
  return value === "" || list.some(([v]) => String(v) === String(value)) ? list : [...list, [value, +value < 0 ? "No reminder" : `${value} minutes before`]];
}
