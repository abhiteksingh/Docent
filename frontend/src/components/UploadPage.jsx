export default function UploadPage({ title, text, types = 'PDF, Word, PowerPoint, Excel, CSV, text or Markdown', upload: { getRootProps, getInputProps, isDragActive, uploading } }) {
  return (
    <div className="view page">
      <div>
        <h1>{title}</h1>
        <p>{text}</p>
        <div {...getRootProps({ className: 'drop', 'data-over': isDragActive })}>
          <input {...getInputProps({ 'aria-label': 'Choose files' })} />
          <b>{uploading ? 'Sending your file' : 'Drop your files here, or click to choose'}</b>
          <span>{uploading ? 'This can take a moment.' : types}</span>
        </div>
      </div>
    </div>
  );
}
