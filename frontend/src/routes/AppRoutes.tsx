import React from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import MainLayout from '../layouts/MainLayout';
import LandingPage from '../pages/LandingPage';
import LoginPage from '../pages/LoginPage';
import RegisterPage from '../pages/RegisterPage';
import VerifyEmailPage from '../pages/VerifyEmailPage';
import VerifyAccessLinkPage from '../pages/VerifyAccessLinkPage';
import ChoosePurposePage from '../pages/ChoosePurposePage';
import ForgotPasswordPage from '../pages/ForgotPasswordPage';
import ResetPasswordPage from '../pages/ResetPasswordPage';
import DevEmailsPage from '../pages/DevEmailsPage';
import CarsPage from '../pages/CarsPage';
import CarDetailsPage from '../pages/CarDetailsPage';
import MyBookingsPage from '../pages/MyBookingsPage';
import BookingDetailsPage from '../pages/BookingDetailsPage';
import CustomerDashboardPage from '../pages/CustomerDashboardPage';
import DriversDiscoveryPage from '../pages/DriversDiscoveryPage';
import CustomerProfilePage from '../pages/CustomerProfilePage';
import CustomerSupportPage from '../pages/CustomerSupportPage';
import CustomerVerificationPage from '../pages/CustomerVerificationPage';
import OwnerDashboardPage from '../pages/OwnerDashboardPage';
import OwnerCarsPage from '../pages/OwnerCarsPage';
import OwnerEarningsPage from '../pages/OwnerEarningsPage';
import DriverDashboardPage from '../pages/DriverDashboardPage';
import DriverProfilePage from '../pages/DriverProfilePage';
import DriverTripExecutionPage from '../pages/DriverTripExecutionPage';
import DriverEarningsPage from '../pages/DriverEarningsPage';
import AdminDashboardPage from '../pages/AdminDashboardPage';
import AdminDriversPage from '../pages/AdminDriversPage';
import AdminCarsPage from '../pages/AdminCarsPage';
import AdminCustomersPage from '../pages/AdminCustomersPage';
import AdminPayoutsPage from '../pages/AdminPayoutsPage';
import AdminSettlementsPage from '../pages/AdminSettlementsPage';
import AdminSupportPage from '../pages/AdminSupportPage';
import AdminOwnersPage from '../pages/AdminOwnersPage';
import AdminBookingsPage from '../pages/AdminBookingsPage';
import AdminOperationsPage from '../pages/AdminOperationsPage';
import NotificationsPage from '../pages/NotificationsPage';
import ProtectedRoute from '../components/auth/ProtectedRoute';

export const AppRoutes: React.FC = () => {
  return (
    <Routes>
      <Route element={<MainLayout />}>
        {/* Public Routes */}
        <Route path="/" element={<LandingPage />} />
        <Route path="/cars" element={<CarsPage />} />
        <Route path="/cars/:carId" element={<CarDetailsPage />} />
        <Route path="/drivers" element={<DriversDiscoveryPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/verify-email" element={<VerifyEmailPage />} />
        <Route path="/auth/verify-access" element={<VerifyAccessLinkPage />} />
        <Route
          path="/choose-purpose"
          element={
            <ProtectedRoute>
              <ChoosePurposePage />
            </ProtectedRoute>
          }
        />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/dev/emails" element={<DevEmailsPage />} />

        {/* Customer Protected Routes */}
        <Route
          path="/customer/dashboard"
          element={
            <ProtectedRoute allowedRoles={['CUSTOMER']}>
              <CustomerDashboardPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customer/profile"
          element={
            <ProtectedRoute allowedRoles={['CUSTOMER']}>
              <CustomerProfilePage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customer/support"
          element={
            <ProtectedRoute allowedRoles={['CUSTOMER']}>
              <CustomerSupportPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customer/verification"
          element={
            <ProtectedRoute allowedRoles={['CUSTOMER']}>
              <CustomerVerificationPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/bookings"
          element={
            <ProtectedRoute>
              <MyBookingsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/bookings/:bookingId"
          element={
            <ProtectedRoute>
              <BookingDetailsPage />
            </ProtectedRoute>
          }
        />

        {/* Owner Protected Fleet & Earnings Routes */}
        <Route
          path="/owner/dashboard"
          element={
            <ProtectedRoute allowedRoles={['OWNER', 'CAR_OWNER']}>
              <OwnerDashboardPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/owner/cars"
          element={
            <ProtectedRoute allowedRoles={['OWNER', 'CAR_OWNER']}>
              <OwnerCarsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/owner/earnings"
          element={
            <ProtectedRoute allowedRoles={['OWNER', 'CAR_OWNER']}>
              <OwnerEarningsPage />
            </ProtectedRoute>
          }
        />

        {/* Driver Protected Onboarding, Trips & Earnings Routes */}
        <Route
          path="/driver/dashboard"
          element={
            <ProtectedRoute allowedRoles={['DRIVER']}>
              <DriverDashboardPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/driver/profile"
          element={
            <ProtectedRoute allowedRoles={['DRIVER']}>
              <DriverProfilePage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/driver/availability"
          element={
            <ProtectedRoute allowedRoles={['DRIVER']}>
              <DriverDashboardPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/driver/trips/:bookingId"
          element={
            <ProtectedRoute allowedRoles={['DRIVER']}>
              <DriverTripExecutionPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/driver/earnings"
          element={
            <ProtectedRoute allowedRoles={['DRIVER']}>
              <DriverEarningsPage />
            </ProtectedRoute>
          }
        />

        {/* Shared Authenticated Notifications Inbox */}
        <Route
          path="/notifications"
          element={
            <ProtectedRoute>
              <NotificationsPage />
            </ProtectedRoute>
          }
        />

        {/* Admin Protected Command Center Routes */}
        <Route
          path="/admin/dashboard"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminDashboardPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/owners"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminOwnersPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/bookings"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminBookingsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/operations"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminOperationsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/drivers"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminDriversPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/cars"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminCarsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/customers"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminCustomersPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/payouts"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminPayoutsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/settlements"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminSettlementsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/support"
          element={
            <ProtectedRoute allowedRoles={['ADMIN']}>
              <AdminSupportPage />
            </ProtectedRoute>
          }
        />

        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
};

export default AppRoutes;
