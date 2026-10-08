export const DAYS = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"];

// Dates are local calendar dates, not UTC instants. Date + weekdays is an intersection.
export function dateKey(date) {
  if (!date) return "";
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

export function occursOn(schedule, date) {
  if (!date || !schedule.active) return false;
  if (schedule.date && schedule.date !== dateKey(date)) return false;
  const weekday = DAYS[(date.getDay() + 6) % 7];
  return !(schedule.days || []).length || schedule.days.includes(weekday);
}

export function minutes(time) {
  if (!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(time || "")) return null;
  const [hour, minute] = time.split(":").map(Number);
  return hour * 60 + minute;
}

export function validTiming(form) {
  const start = minutes(form.start_time);
  const end = form.end_time ? minutes(form.end_time) : null;
  return start !== null && (!form.end_time || (end !== null && end > start));
}
