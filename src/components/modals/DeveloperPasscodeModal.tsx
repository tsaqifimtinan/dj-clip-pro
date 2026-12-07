import React, { useState } from 'react';
import { Lock } from 'lucide-react';

interface DeveloperPasscodeModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (passcode: string) => void;
  passcodeError: string;
  setPasscodeError: (err: string) => void;
}

export const DeveloperPasscodeModal: React.FC<DeveloperPasscodeModalProps> = ({
  isOpen,
  onClose,
  onSubmit,
  passcodeError,
  setPasscodeError,
}) => {
  const [passcodeInput, setPasscodeInput] = useState('');

  if (!isOpen) return null;

  const handleClose = () => {
    setPasscodeInput('');
    setPasscodeError('');
    onClose();
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit(passcodeInput);
  };

  return (
    <div className="custom-confirm-modal-overlay" style={{ zIndex: 10006 }}>
      <div
        className="custom-confirm-modal-card"
        style={{
          maxWidth: '440px',
          background: 'var(--page)',
          border: '1.5px solid var(--line)',
          textAlign: 'left',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid var(--line)',
            paddingBottom: '0.75rem',
            marginBottom: '1rem',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <Lock size={16} color="#00f0ff" />
            <span
              style={{
                fontFamily: 'var(--font-sans)',
                fontWeight: 800,
                fontSize: '0.9rem',
                color: 'var(--ink)',
                letterSpacing: 0,
              }}
            >
              VERIFIKASI AKSES
            </span>
          </div>
          <button
            type="button"
            onClick={handleClose}
            style={{
              background: 'transparent',
              border: 'none',
              color: 'var(--text-muted)',
              cursor: 'pointer',
              fontSize: '1.1rem',
            }}
            aria-label="Tutup"
          >
            ✕
          </button>
        </div>

        <p style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', marginBottom: '1rem', lineHeight: 1.5 }}>
          Fitur ini sedang dalam perbaikan dan pemeliharaan sistem. Masukkan passcode untuk melanjutkan:
        </p>

        <form onSubmit={handleSubmit}>
          <input
            type="password"
            placeholder="Masukkan passcode..."
            value={passcodeInput}
            onChange={(e) => {
              setPasscodeInput(e.target.value);
              setPasscodeError('');
            }}
            style={{
              width: '100%',
              padding: '0.65rem 0.8rem',
              background: 'var(--fill-antarctica)',
              border: passcodeError ? '1px solid var(--error)' : '1px solid var(--line)',
              color: 'var(--ink)',
              borderRadius: 0,
              marginBottom: '0.5rem',
              fontSize: '0.88rem',
              boxSizing: 'border-box',
            }}
            autoFocus
          />
          {passcodeError && (
            <div style={{ color: 'var(--error)', fontSize: '0.75rem', marginBottom: '0.75rem', fontWeight: 600 }}>
              [!] {passcodeError}
            </div>
          )}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.6rem', marginTop: '1rem' }}>
            <button
              type="button"
              onClick={handleClose}
              style={{
                padding: '0.5rem 1rem',
                background: 'var(--fill-antarctica)',
                border: 'none',
                color: 'var(--ink)',
                borderRadius: 0,
                cursor: 'pointer',
                fontSize: '0.8rem',
              }}
            >
              Batal
            </button>
            <button
              type="submit"
              style={{
                padding: '0.5rem 1.25rem',
                background: 'var(--fill-antarctica)',
                border: 'none',
                color: 'var(--on-fill)',
                fontWeight: 700,
                borderRadius: 0,
                cursor: 'pointer',
                fontSize: '0.82rem',
              }}
            >
              Buka Akses
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
