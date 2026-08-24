import { HashRouter, Navigate, Route, Routes } from 'react-router-dom';

import RequireAuth from '../components/RequireAuth';
import MainLayout from './layout/MainLayout';
import AuthPage from '../features/auth/AuthPage';
import CourseDetailPage from '../features/courses/CourseDetailPage';
import HomePage from '../features/courses/HomePage';
import NewCoursePage from '../features/courses/NewCoursePage';
import CoursePlanPage from '../features/planning/CoursePlanPage';
import KnowledgeGraphPage from '../features/knowledge/KnowledgeGraphPage';
import OnboardingPage from '../features/onboarding/OnboardingPage';
import PracticePage from '../features/practice/PracticePage';
import ProfilePage from '../features/profile/ProfilePage';
import WrongAnswersPage from '../features/review/WrongAnswersPage';
import WrongRedoPage from '../features/review/WrongRedoPage';
import VariantPracticePage from '../features/variants/VariantPracticePage';


export default function AppRouter() {
  return (
    <HashRouter>
      <Routes>
        <Route path="/" element={<OnboardingPage />} />
        <Route path="/auth" element={<AuthPage />} />
        <Route element={<RequireAuth />}>
          <Route path="/new-course" element={<NewCoursePage />} />
          <Route path="/course-plan/:id" element={<CoursePlanPage />} />
          <Route path="/variant-practice/:id" element={<VariantPracticePage />} />
          <Route path="/knowledge-graph/:id?" element={<KnowledgeGraphPage />} />
          <Route path="/wrong-redo/:id" element={<WrongRedoPage />} />
          <Route path="/practice/:courseId/:taskId" element={<PracticePage />} />
          <Route element={<MainLayout />}>
            <Route path="/home" element={<HomePage />} />
            <Route path="/course/:id" element={<CourseDetailPage />} />
            <Route path="/wrong-answers/:id?" element={<WrongAnswersPage />} />
            <Route path="/profile" element={<ProfilePage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </HashRouter>
  );
}
