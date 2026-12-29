import { useState } from 'react';
import { useDropzone } from 'react-dropzone';
import { UPLOAD_ACCEPT, MAX_UPLOAD_SIZE, validateUploadFiles } from '../uploadValidation';
import API_BASE, { authFetch, parseErrorDetail, formatDropRejectionError } from '../api';
import { useUploadSelection } from './useUploadSelection';

export function useUpload(workspace, { chatId, setChatId, setMessages, setChats, setError }) {
  const { state: uploadSelection, invalidate, begin: beginUpload, end: endUpload } = useUploadSelection(chatId);
  const [uploading, setUploading] = useState(false);

  const onDrop = async (acceptedFiles, rejectedFiles = []) => {
    if (rejectedFiles.length || !acceptedFiles || acceptedFiles.length === 0) return;
    const validationError = validateUploadFiles(acceptedFiles);
    if (validationError) {
      setError(validationError);
      return;
    }
    const uploadRevision = beginUpload();
    setUploading(true);
    setError(null);

    try {
      const formData = new FormData();
      acceptedFiles.forEach((file) => {
        formData.append("files", file);
      });

      const response = await authFetch(`${API_BASE}/upload?workspace_type=${workspace}`, {
        method: "POST",
        body: formData,
        timeoutMs: 120000
      });

      if (!response.ok) {
        throw new Error(await parseErrorDetail(response, "That didn't upload. Please try again."));
      }
      const data = await response.json();

      if (!uploadSelection.current.mounted) return;
      if (uploadSelection.current.revision === uploadRevision.revision && uploadSelection.current.upload === uploadRevision.upload) {
        setChatId(data.chat_id);
        setMessages([]);
      }
      setChats(prev => [
        {
          chat_id: data.chat_id,
          title: data.title,
          status: data.status,
          workspace_type: workspace
        },
        ...prev
      ]);
    }
    catch (err) {
      console.error(err);
      if (uploadSelection.current.mounted && uploadSelection.current.revision === uploadRevision.revision && uploadSelection.current.upload === uploadRevision.upload)
        setError(err.message || "That didn't upload. Please try again.");
    }
    finally {
      if (endUpload() === 0 && uploadSelection.current.mounted) setUploading(false);
    }
  };

  const dropzone = useDropzone({
    onDrop,
    onDropRejected: (rejections) => setError(`${formatDropRejectionError(rejections)} Nothing was uploaded.`),
    maxSize: MAX_UPLOAD_SIZE,
    accept: UPLOAD_ACCEPT
  });

  return { ...dropzone, uploading, invalidate };
}
