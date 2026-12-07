import { useRef, useState } from "react";
import { api } from "../api";
import { Button, Icon, useToast } from "../ui";

const MAX_BYTES = 5 * 1024 * 1024;

export default function Resume() {
  const toast = useToast();
  const inputRef = useRef(null);
  const [file, setFile] = useState(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState("");

  const pick = (f) => {
    if (!f) return;
    if (f.type !== "application/pdf" && !f.name.toLowerCase().endsWith(".pdf")) { toast.push("Please choose a PDF file.", "error"); return; }
    if (f.size > MAX_BYTES) { toast.push("That file is larger than 5 MB.", "error"); return; }
    setFile(f);
    setPreview("");
  };

  const upload = async () => {
    setBusy(true);
    try {
      const res = await api.uploadResume(file);
      setPreview(res.preview || "");
      toast.push("Resume uploaded. Your next interview will use it.", "success");
    } catch (e) {
      toast.push(e.message, "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="container page" style={{ maxWidth: 760 }}>
      <div className="rise">
        <div className="eyebrow">Resume</div>
        <h1 className="h1 mt-8">Make it about you.</h1>
        <p className="muted" style={{ margin: "8px 0 0" }}>Upload your resume as a PDF. Your next interview opens with a question drawn from the skills and projects on it.</p>
      </div>

      <div className="card mt-32 rise d1">
        <div
          className={`drop${over ? " over" : ""}`}
          role="button" tabIndex={0}
          onClick={() => inputRef.current && inputRef.current.click()}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inputRef.current && inputRef.current.click(); } }}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}
        >
          <Icon name={file ? "file" : "upload"} size={34} style={{ color: "var(--violet-2)" }} />
          <div className="h3 mt-16">{file ? file.name : "Drop your PDF here"}</div>
          <div className="small muted mt-8">{file ? `${(file.size / 1024).toFixed(0)} KB. Click to choose a different file.` : "or click to browse. PDF only, up to 5 MB."}</div>
          <input ref={inputRef} type="file" accept="application/pdf,.pdf" hidden onChange={(e) => pick(e.target.files[0])} />
        </div>
        <div className="row between wrap gap-16 mt-24">
          <span className="tiny muted">Your file is read for text on the server. Nothing is shared with other users.</span>
          <Button variant="primary" icon="upload" disabled={!file} loading={busy} onClick={upload}>Upload resume</Button>
        </div>
        {preview && (
          <div className="mt-24">
            <div className="label mb-8">Extracted text (preview)</div>
            <div className="preview">{preview}</div>
          </div>
        )}
      </div>
    </div>
  );
}
