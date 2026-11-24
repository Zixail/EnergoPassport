import { Link } from 'react-router-dom';
import { Card } from '../components/ui/Card';

export function NotFoundPage() {
  return (
    <Card className="mx-auto max-w-lg text-center">
      <div className="text-4xl font-bold text-post-blue">404</div>
      <p className="mt-2 text-sm text-slate-600">Такой страницы нет в системе.</p>
      <Link
        to="/"
        className="mt-4 inline-block rounded-lg bg-post-blue px-4 py-2 text-sm font-semibold text-white hover:bg-post-navy"
      >
        На главную
      </Link>
    </Card>
  );
}
