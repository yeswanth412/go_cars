import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  getAdminSupportTickets,
  getAdminSupportTicket,
  updateAdminSupportTicket,
  addAdminSupportMessage,
} from '../api/admin';
import type { SupportTicket } from '../types/customer';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';
import {
  MessageSquareIcon,
  SendIcon,
} from '../components/common/Icons';

export const AdminSupportPage: React.FC = () => {
  const [tickets, setTickets] = useState<SupportTicket[]>([]);
  const [selectedTicket, setSelectedTicket] = useState<SupportTicket | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [ticketLoading, setTicketLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Filters
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [categoryFilter, setCategoryFilter] = useState<string>('');

  // Triage state
  const [newStatus, setNewStatus] = useState<string>('');
  const [newPriority, setNewPriority] = useState<string>('');
  const [adminNotes, setAdminNotes] = useState<string>('');
  const [updatingTriage, setUpdatingTriage] = useState<boolean>(false);

  // Message reply
  const [replyText, setReplyText] = useState<string>('');
  const [replySubmitting, setReplySubmitting] = useState<boolean>(false);

  useEffect(() => {
    loadTickets();
  }, [statusFilter, categoryFilter]);

  async function loadTickets() {
    setLoading(true);
    setError(null);
    try {
      const res = await getAdminSupportTickets(
        statusFilter || undefined,
        categoryFilter || undefined
      );
      setTickets(res.items || []);
      if (res.items && res.items.length > 0 && !selectedTicket) {
        loadDetail(res.items[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load support tickets.');
    } finally {
      setLoading(false);
    }
  }

  async function loadDetail(ticketId: string) {
    setTicketLoading(true);
    try {
      const t = await getAdminSupportTicket(ticketId);
      setSelectedTicket(t);
      setNewStatus(t.status);
      setNewPriority(t.priority);
      setAdminNotes(t.admin_notes || '');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load ticket details.');
    } finally {
      setTicketLoading(false);
    }
  }

  const handleUpdateTriage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTicket) return;

    setUpdatingTriage(true);
    setError(null);
    try {
      const updated = await updateAdminSupportTicket(selectedTicket.id, {
        status: newStatus,
        priority: newPriority,
        admin_notes: adminNotes.trim() || undefined,
      });
      setSelectedTicket(updated);
      setTickets(tickets.map((t) => (t.id === updated.id ? updated : t)));
      setSuccessMsg('Ticket triage & notes updated.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update ticket triage.');
    } finally {
      setUpdatingTriage(false);
    }
  };

  const handleSendAdminReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTicket || !replyText.trim()) return;

    setReplySubmitting(true);
    setError(null);
    try {
      const newMsg = await addAdminSupportMessage(selectedTicket.id, replyText.trim());
      setSelectedTicket({
        ...selectedTicket,
        messages: [...selectedTicket.messages, newMsg],
      });
      setReplyText('');
      setSuccessMsg('Admin reply sent to customer.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to post reply.');
    } finally {
      setReplySubmitting(false);
    }
  };

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <Link to="/admin/dashboard" style={{ fontSize: '0.85rem', color: 'var(--primary)', fontWeight: 600 }}>
            ← Back to Admin Command Center
          </Link>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: '0.25rem 0 0', color: 'var(--text-main)' }}>
            Support Tickets & Incident Triage
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.25rem' }}>
            Investigate customer trip issues, vehicle disputes, and post official responses.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={loadTickets}>
          Refresh Tickets
        </Button>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}
      {successMsg && (
        <div className="alert alert-success" style={{ marginBottom: '1.5rem', padding: '1rem', borderRadius: 'var(--radius-sm)' }}>
          {successMsg}
        </div>
      )}

      {/* Filter Bar */}
      <div className="card" style={{ padding: '1rem', marginBottom: '1.5rem', display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <label htmlFor="admin-status-filter" style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>Status:</label>
          <select
            id="admin-status-filter"
            className="form-input"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            style={{ minWidth: '130px' }}
          >
            <option value="">All Statuses</option>
            <option value="OPEN">Open</option>
            <option value="IN_PROGRESS">In Progress</option>
            <option value="RESOLVED">Resolved</option>
            <option value="CLOSED">Closed</option>
          </select>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <label htmlFor="admin-category-filter" style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>Category:</label>
          <select
            id="admin-category-filter"
            className="form-input"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            style={{ minWidth: '150px' }}
          >
            <option value="">All Categories</option>
            <option value="GENERAL">General</option>
            <option value="BILLING">Billing & Payments</option>
            <option value="VEHICLE_CONDITION">Vehicle Condition</option>
            <option value="TRIP_SAFETY">Trip & Safety</option>
          </select>
        </div>
      </div>

      {/* Master / Detail Layout */}
      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading support queue..." />
        </div>
      ) : tickets.length === 0 ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <MessageSquareIcon size={48} color="var(--border-color)" />
          <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>No Tickets Found</h3>
          <p>No support tickets match the selected filters.</p>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 1fr) 2fr', gap: '1.5rem' }}>
          {/* Ticket List */}
          <div className="card" style={{ padding: '1rem', height: 'fit-content', maxHeight: '750px', overflowY: 'auto' }}>
            <h2 style={{ fontSize: '1rem', fontWeight: 700, margin: '0 0 1rem', paddingBottom: '0.5rem', borderBottom: '1px solid var(--border-color)' }}>
              Queue ({tickets.length})
            </h2>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              {tickets.map((t) => (
                <div
                  key={t.id}
                  onClick={() => loadDetail(t.id)}
                  style={{
                    padding: '0.85rem',
                    borderRadius: 'var(--radius-sm)',
                    border: `1px solid ${selectedTicket?.id === t.id ? 'var(--primary)' : 'var(--border-color)'}`,
                    backgroundColor: selectedTicket?.id === t.id ? 'rgba(225, 29, 72, 0.04)' : 'transparent',
                    cursor: 'pointer',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.35rem' }}>
                    <span style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--text-muted)' }}>
                      #{t.user_id} • {t.category}
                    </span>
                    <StatusBadge status={t.status} />
                  </div>
                  <div style={{ fontWeight: 600, fontSize: '0.9rem', color: 'var(--text-main)', marginBottom: '0.25rem' }}>
                    {t.subject}
                  </div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                    Priority: <strong>{t.priority}</strong> • {new Date(t.created_at).toLocaleDateString()}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Ticket Inspector & Thread */}
          <div className="card" style={{ padding: '1.5rem', display: 'flex', flexDirection: 'column' }}>
            {ticketLoading ? (
              <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
                <LoadingSpinner size="md" text="Loading ticket details..." />
              </div>
            ) : selectedTicket ? (
              <>
                {/* Header */}
                <div style={{ paddingBottom: '1rem', borderBottom: '1px solid var(--border-color)', marginBottom: '1.25rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem' }}>
                    <div>
                      <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                        Ticket #{selectedTicket.id} (Customer User #{selectedTicket.user_id})
                      </span>
                      <h2 style={{ fontSize: '1.35rem', fontWeight: 800, margin: '0.25rem 0', color: 'var(--text-main)' }}>
                        {selectedTicket.subject}
                      </h2>
                      <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)', display: 'flex', gap: '1rem' }}>
                        <span>Category: <strong>{selectedTicket.category}</strong></span>
                        {selectedTicket.booking_id && (
                          <span>Booking: <strong>{selectedTicket.booking_id.slice(0, 8)}...</strong></span>
                        )}
                      </div>
                    </div>
                    <StatusBadge status={selectedTicket.status} />
                  </div>
                  <div style={{ marginTop: '0.75rem', padding: '0.85rem', backgroundColor: 'var(--bg-secondary)', borderRadius: 'var(--radius-sm)', fontSize: '0.9rem' }}>
                    {selectedTicket.description}
                  </div>
                </div>

                {/* Triage Controls Form */}
                <form onSubmit={handleUpdateTriage} style={{ padding: '1rem', backgroundColor: 'rgba(2, 132, 199, 0.04)', border: '1px solid rgba(2, 132, 199, 0.2)', borderRadius: 'var(--radius-sm)', marginBottom: '1.5rem' }}>
                  <span style={{ fontSize: '0.8rem', fontWeight: 700, color: '#0369a1', display: 'block', marginBottom: '0.5rem' }}>
                    Triage & Admin Controls
                  </span>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
                    <div>
                      <label className="form-label" htmlFor="ticket-status-ctrl" style={{ fontSize: '0.75rem' }}>Status</label>
                      <select
                        id="ticket-status-ctrl"
                        className="form-input"
                        value={newStatus}
                        onChange={(e) => setNewStatus(e.target.value)}
                        style={{ fontSize: '0.85rem', padding: '0.35rem 0.5rem' }}
                      >
                        <option value="OPEN">OPEN</option>
                        <option value="IN_PROGRESS">IN_PROGRESS</option>
                        <option value="RESOLVED">RESOLVED</option>
                        <option value="CLOSED">CLOSED</option>
                      </select>
                    </div>

                    <div>
                      <label className="form-label" htmlFor="ticket-priority-ctrl" style={{ fontSize: '0.75rem' }}>Priority</label>
                      <select
                        id="ticket-priority-ctrl"
                        className="form-input"
                        value={newPriority}
                        onChange={(e) => setNewPriority(e.target.value)}
                        style={{ fontSize: '0.85rem', padding: '0.35rem 0.5rem' }}
                      >
                        <option value="LOW">LOW</option>
                        <option value="NORMAL">NORMAL</option>
                        <option value="HIGH">HIGH</option>
                        <option value="URGENT">URGENT</option>
                      </select>
                    </div>
                  </div>

                  <div style={{ marginBottom: '0.75rem' }}>
                    <label className="form-label" htmlFor="admin-notes-ctrl" style={{ fontSize: '0.75rem' }}>Internal Admin Notes</label>
                    <input
                      id="admin-notes-ctrl"
                      type="text"
                      className="form-input"
                      placeholder="Notes for platform staff only (e.g. refund pending approval)"
                      value={adminNotes}
                      onChange={(e) => setAdminNotes(e.target.value)}
                      style={{ fontSize: '0.85rem' }}
                    />
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                    <Button type="submit" variant="primary" size="sm" isLoading={updatingTriage}>
                      Save Triage
                    </Button>
                  </div>
                </form>

                {/* Message Thread */}
                <div style={{ flex: 1, minHeight: '180px', maxHeight: '350px', overflowY: 'auto', marginBottom: '1.25rem', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
                  {selectedTicket.messages && selectedTicket.messages.length > 0 ? (
                    selectedTicket.messages.map((m) => {
                      const isAdmin = m.sender_role === 'ADMIN';
                      return (
                        <div
                          key={m.id}
                          style={{
                            alignSelf: isAdmin ? 'flex-end' : 'flex-start',
                            maxWidth: '75%',
                            padding: '0.85rem',
                            borderRadius: 'var(--radius-sm)',
                            backgroundColor: isAdmin ? 'rgba(225, 29, 72, 0.08)' : 'var(--bg-secondary)',
                            border: `1px solid ${isAdmin ? 'rgba(225, 29, 72, 0.2)' : 'var(--border-color)'}`,
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1rem', marginBottom: '0.25rem', fontSize: '0.75rem' }}>
                            <strong style={{ color: isAdmin ? 'var(--primary)' : 'var(--text-main)' }}>
                              {m.sender_name} ({m.sender_role})
                            </strong>
                            <span style={{ color: 'var(--text-muted)' }}>
                              {new Date(m.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                            </span>
                          </div>
                          <div style={{ fontSize: '0.875rem', color: 'var(--text-main)', whiteSpace: 'pre-wrap' }}>
                            {m.message}
                          </div>
                        </div>
                      );
                    })
                  ) : (
                    <div style={{ textAlign: 'center', padding: '1.5rem', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                      No messages yet in this ticket.
                    </div>
                  )}
                </div>

                {/* Admin Reply Input */}
                <form onSubmit={handleSendAdminReply} style={{ display: 'flex', gap: '0.75rem' }}>
                  <input
                    type="text"
                    className="form-input"
                    placeholder="Type official admin response to user..."
                    value={replyText}
                    onChange={(e) => setReplyText(e.target.value)}
                    style={{ flex: 1 }}
                  />
                  <Button type="submit" variant="primary" isLoading={replySubmitting} disabled={!replyText.trim()}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                      <SendIcon size={16} />
                      <span>Post Reply</span>
                    </span>
                  </Button>
                </form>
              </>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
};

export default AdminSupportPage;
