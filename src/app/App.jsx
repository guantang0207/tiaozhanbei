import { ToastProvider } from '../components/Toast';
import AppRouter from './router';


export default function App() {
  return (
    <ToastProvider>
      <AppRouter />
    </ToastProvider>
  );
}
