export const UPLOAD_ACCEPT = {
  'application/pdf': ['.pdf'],
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
  'application/vnd.openxmlformats-officedocument.presentationml.presentation': ['.pptx'],
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'],
  'text/csv': ['.csv'],
  'text/plain': ['.txt', '.md'],
};

export const MAX_UPLOAD_SIZE = 20 * 1024 * 1024;

export const unsupportedFile = name => `“${name}” isn't supported. Use PDF, .docx, .pptx, .xlsx, .csv, .txt or .md.`;
export const oversizedFile = name => `“${name}” is over the 20 MB limit.`;

export function validateUploadFiles(files) {
  for (const file of files) {
    if (!Object.values(UPLOAD_ACCEPT).flat().some(ext => file.name.toLowerCase().endsWith(ext))) {
      return unsupportedFile(file.name);
    }
    if (file.size > MAX_UPLOAD_SIZE) {
      return oversizedFile(file.name);
    }
  }
  return null;
}
