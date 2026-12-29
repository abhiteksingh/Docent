import { citationLocation } from '../utils/citationLocation';

export default function FileLine({ line, fileName }) {
  const filename = line.filename || fileName;
  return (
    <div className="slip">
      <small><span>{filename}</span>{line.page && <span>{citationLocation({ filename, page: line.page })}</span>}</small>
      <blockquote className="lines">
        {line.before && <span className="beside">{line.before} </span>}
        <mark>{line.text}</mark>
        {line.after && <span className="beside"> {line.after}</span>}
      </blockquote>
    </div>
  );
}
