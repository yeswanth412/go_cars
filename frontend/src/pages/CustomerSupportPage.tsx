import React, { useEffect, useState } from 'react';
import {
  getCustomerSupportTickets,
  getCustomerSupportTicket,
  createSupportTicket,
  addSupportTicketMessage,
} from '../api/customer';
import type { SupportTicket, SupportTicketCreateData } from '../types/customer';
import LoadingSpinner from '../components/common/LoadingSpinner';
import ErrorAlert from '../components/common/ErrorAlert';
import Button from '../components/common/Button';
import StatusBadge from '../components/common/StatusBadge';
import {
  MessageSquareIcon,
  PlusIcon,
  SendIcon,
} from '../components/common/Icons';

export const CustomerSupportPage: React.FC = () => {
  const [tickets, setTickets] = useState<SupportTicket[]>([]);
  const [selectedTicket, setSelectedTicket] = useState<SupportTicket | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [ticketLoading, setTicketLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // New ticket modal state
  const [isCreating, setIsCreating] = useState<boolean>(false);
  const [newSubject, setNewSubject] = useState<string>('');
  const [newCategory, setNewCategory] = useState<string>('GENERAL');
  const [newPriority, setNewPriority] = useState<string>('NORMAL');
  const [newBookingId, setNewBookingId] = useState<string>('');
  const [newDescription, setNewDescription] = useState<string>('');
  const [createSubmitting, setCreateSubmitting] = useState<boolean>(false);

  // Message reply state
  const [replyText, setReplyText] = useState<string>('');
  const [replySubmitting, setReplySubmitting] = useState<boolean>(false);

  useEffect(() => {
    loadTickets();
  }, []);

  async function loadTickets() {
    setLoading(true);
    setError(null);
    try {
      const res = await getCustomerSupportTickets();
      setTickets(res.items || []);
      if (res.items && res.items.length > 0 && !selectedTicket) {
        loadTicketDetail(res.items[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load support tickets.');
    } finally {
      setLoading(false);
    }
  }

  async function loadTicketDetail(ticketId: string) {
    setTicketLoading(true);
    try {
      const data = await getCustomerSupportTicket(ticketId);
      setSelectedTicket(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load ticket details.');
    } finally {
      setTicketLoading(false);
    }
  }

  const handleCreateTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSubject.trim() || !newDescription.trim()) return;

    setCreateSubmitting(true);
    setError(null);
    try {
      const payload: SupportTicketCreateData = {
        subject: newSubject.trim(),
        category: newCategory,
        priority: newPriority,
        description: newDescription.trim(),
        booking_id: newBookingId.trim() || null,
      };
      const created = await createSupportTicket(payload);
      setIsCreating(false);
      setNewSubject('');
      setNewDescription('');
      setNewBookingId('');
      await loadTickets();
      setSelectedTicket(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create support ticket.');
    } finally {
      setCreateSubmitting(false);
    }
  };

  const handleSendReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTicket || !replyText.trim()) return;

    setReplySubmitting(true);
    setError(null);
    try {
      const newMsg = await addSupportTicketMessage(selectedTicket.id, {
        message: replyText.trim(),
      });
      setSelectedTicket({
        ...selectedTicket,
        messages: [...selectedTicket.messages, newMsg],
      });
      setReplyText('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to post reply.');
    } finally {
      setReplySubmitting(false);
    }
  };

  return (
    <div className="container" style={{ padding: '2rem 1rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '2rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h1 style={{ fontSize: '1.85rem', fontWeight: 800, margin: 0, color: 'var(--text-main)' }}>
            Customer Support & Assistance
          </h1>
          <p style={{ color: 'var(--text-muted)', marginTop: '0.35rem' }}>
            Submit tickets for trip inquiries, billing reconciliation, or vehicle condition reports.
          </p>
        </div>
        <Button variant="primary" onClick={() => setIsCreating(true)}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}>
            <PlusIcon size={16} />
            <span>Create New Ticket</span>
          </span>
        </Button>
      </div>

      {error && <ErrorAlert message={error} onClose={() => setError(null)} />}

      {/* Creation Modal / Form */}
      {isCreating && (
        <div className="card" style={{ padding: '1.5rem', marginBottom: '2rem', border: '1px solid var(--primary)' }}>
          <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: '0 0 1rem', color: 'var(--text-main)' }}>
            Open a Support Ticket
          </h2>
          <form onSubmit={handleCreateTicket}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginBottom: '1rem' }}>
              <div className="form-group">
                <label className="form-label" htmlFor="ticket-category">Category</label>
                <select
                  id="ticket-category"
                  className="form-input"
                  value={newCategory}
                  onChange={(e) => setNewCategory(e.target.value)}
                >
                  <option value="GENERAL">General Inquiry</option>
                  <option value="BILLING">Billing & Payments</option>
                  <option value="VEHICLE_CONDITION">Vehicle Condition</option>
                  <option value="TRIP_SAFETY">Trip & Roadside Safety</option>
                </select>
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="ticket-priority">Priority</label>
                <select
                  id="ticket-priority"
                  className="form-input"
                  value={newPriority}
                  onChange={(e) => setNewPriority(e.target.value)}
                >
                  <option value="LOW">Low</option>
                  <option value="NORMAL">Normal</option>
                  <option value="HIGH">High</option>
                  <option value="URGENT">Urgent (Safety)</option>
                </select>
              </div>

              <div className="form-group">
                <label className="form-label" htmlFor="booking-ref">Related Booking ID (Optional)</label>
                <input
                  id="booking-ref"
                  type="text"
                  className="form-input"
                  placeholder="e.g. 550e8400-e29b-..."
                  value={newBookingId}
                  onChange={(e) => setNewBookingId(e.target.value)}
                />
              </div>
            </div>

            <div className="form-group" style={{ marginBottom: '1rem' }}>
              <label className="form-label" htmlFor="ticket-subject">Subject</label>
              <input
                id="ticket-subject"
                type="text"
                className="form-input"
                placeholder="Brief summary of your inquiry"
                value={newSubject}
                onChange={(e) => setNewSubject(e.target.value)}
                required
              />
            </div>

            <div className="form-group" style={{ marginBottom: '1.5rem' }}>
              <label className="form-label" htmlFor="ticket-desc">Detailed Description</label>
              <textarea
                id="ticket-desc"
                className="form-input"
                rows={4}
                placeholder="Provide complete details including odometer readings, payment reference, or incident locations..."
                value={newDescription}
                onChange={(e) => setNewDescription(e.target.value)}
                required
              />
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
              <Button type="button" variant="outline" onClick={() => setIsCreating(false)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" isLoading={createSubmitting}>
                Submit Support Ticket
              </Button>
            </div>
          </form>
        </div>
      )}

      {/* Tickets Layout: Master / Detail */}
      {loading ? (
        <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
          <LoadingSpinner size="lg" text="Loading tickets..." />
        </div>
      ) : tickets.length === 0 && !isCreating ? (
        <div className="card" style={{ padding: '3rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
          <MessageSquareIcon size={48} color="var(--border-color)" />
          <h3 style={{ marginTop: '1rem', color: 'var(--text-main)' }}>No support tickets open</h3>
          <p>If you experience any issues with bookings or vehicle condition, open a ticket above.</p>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 1fr) 2fr', gap: '1.5rem' }}>
          {/* Ticket List */}
          <div className="card" style={{ padding: '1rem', height: 'fit-content', maxHeight: '700px', overflowY: 'auto' }}>
            <h2 style={{ fontSize: '1rem', fontWeight: 700, margin: '0 0 1rem', paddingBottom: '0.5rem', borderBottom: '1px solid var(--border-color)' }}>
              Your Tickets ({tickets.length})
            </h2>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              {tickets.map((t) => (
                <div
                  key={t.id}
                  onClick={() => loadTicketDetail(t.id)}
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
                      {t.category}
                    </span>
                    <StatusBadge status={t.status} />
                  </div>
                  <div style={{ fontWeight: 600, fontSize: '0.9rem', color: 'var(--text-main)', marginBottom: '0.25rem' }}>
                    {t.subject}
                  </div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                    {new Date(t.created_at).toLocaleDateString()}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Ticket Conversation View */}
          <div className="card" style={{ padding: '1.5rem', display: 'flex', flexDirection: 'column' }}>
            {ticketLoading ? (
              <div style={{ padding: '3rem 1rem', display: 'flex', justifyContent: 'center' }}>
                <LoadingSpinner size="md" text="Loading thread..." />
              </div>
            ) : selectedTicket ? (
              <>
                <div style={{ paddingBottom: '1rem', borderBottom: '1px solid var(--border-color)', marginBottom: '1.25rem' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '1rem', flexWrap: 'wrap' }}>
                    <div>
                      <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                        Ticket ID: {selectedTicket.id}
                      </span>
                      <h2 style={{ fontSize: '1.35rem', fontWeight: 700, margin: '0.25rem 0', color: 'var(--text-main)' }}>
                        {selectedTicket.subject}
                      </h2>
                      <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)', display: 'flex', gap: '1rem' }}>
                        <span>Category: <strong>{selectedTicket.category}</strong></span>
                        <span>Priority: <strong>{selectedTicket.priority}</strong></span>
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

                {/* Message Thread */}
                <div style={{ flex: 1, minHeight: '200px', maxHeight: '400px', overflowY: 'auto', marginBottom: '1.5rem', display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
                  {selectedTicket.messages && selectedTicket.messages.length > 0 ? (
                    selectedTicket.messages.map((m) => {
                      const isCustomer = m.sender_role === 'CUSTOMER';
                      return (
                        <div
                          key={m.id}
                          style={{
                            alignSelf: isCustomer ? 'flex-end' : 'flex-start',
                            maxWidth: '75%',
                            padding: '0.85rem',
                            borderRadius: 'var(--radius-sm)',
                            backgroundColor: isCustomer ? 'rgba(225, 29, 72, 0.08)' : 'var(--bg-secondary)',
                            border: `1px solid ${isCustomer ? 'rgba(225, 29, 72, 0.2)' : 'var(--border-color)'}`,
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1rem', marginBottom: '0.25rem', fontSize: '0.75rem' }}>
                            <strong style={{ color: isCustomer ? 'var(--primary)' : 'var(--text-main)' }}>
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
                    <div style={{ textAlign: 'center', padding: '2rem 1rem', color: 'var(--text-muted)', fontSize: '0.9rem' }}>
                      No replies yet. An agent will respond shortly.
                    </div>
                  )}
                </div>

                {/* Reply Box */}
                {selectedTicket.status !== 'CLOSED' ? (
                  <form onSubmit={handleSendReply} style={{ display: 'flex', gap: '0.75rem' }}>
                    <input
                      type="text"
                      className="form-input"
                      placeholder="Type your response to support..."
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      style={{ flex: 1 }}
                    />
                    <Button type="submit" variant="primary" isLoading={replySubmitting} disabled={!replyText.trim()}>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                        <SendIcon size={16} />
                        <span>Send</span>
                      </span>
                    </Button>
                  </form>
                ) : (
                  <div style={{ padding: '0.75rem', backgroundColor: 'var(--bg-secondary)', textAlign: 'center', borderRadius: 'var(--radius-sm)', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                    This support ticket has been closed.
                  </div>
                )}
              </>
            ) : (
              <div style={{ textAlign: 'center', padding: '3rem 1rem', color: 'var(--text-muted)' }}>
                Select a ticket from the left to view the message thread.
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default CustomerSupportPage;
