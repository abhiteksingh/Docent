export const parseResults = (json) => {
  try {
    return JSON.parse(json || '{}') || {};
  } catch {
    return {};
  }
};

export const unreadable = ({ upload_error: reason }) => ['We couldn’t read this file', typeof reason === 'string' ? reason : 'If it’s a scan, try a PDF with real text in it.'];
