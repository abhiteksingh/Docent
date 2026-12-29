export const localToday = () => {
  const now = new Date();
  return new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

export const daysUntil = (date, today) => (Date.parse(date) - Date.parse(today)) / 86400000;

export const isDue = (card, today = localToday()) => !card.due || card.due <= today;

export const inDays = (days) => (days === 1 ? 'tomorrow' : `in ${days} days`);
