import { useParams } from 'react-router-dom';
import { DocumentWorkspace } from './StudentDocumentsPage.jsx';

export function DocumentReviewPage() {
  const { studentId } = useParams();
  return <section className="max-w-2xl">
    <h1 className="mb-6 text-3xl font-bold">Review documents for student #{studentId}</h1>
    <DocumentWorkspace key={studentId} studentId={studentId} staff />
  </section>;
}
