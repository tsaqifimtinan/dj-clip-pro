import React from 'react';

// Hover glow shared by every credit link (colour itself is pinned in shell.css)
const glowOn = (e: React.MouseEvent<HTMLAnchorElement>): void => {
  e.currentTarget.style.textShadow = '0 0 10px rgba(255, 0, 255, 0.6)';
};
const glowOff = (e: React.MouseEvent<HTMLAnchorElement>): void => {
  e.currentTarget.style.textShadow = 'none';
};

interface CreditLinkProps {
  href: string;
  children: React.ReactNode;
}

const CreditLink: React.FC<CreditLinkProps> = ({ href, children }) => (
  <a
    href={href}
    target="_blank"
    rel="noopener noreferrer"
    className="app-footer-credit"
    onMouseEnter={glowOn}
    onMouseLeave={glowOff}
  >
    {children}
  </a>
);

export const AppFooter: React.FC = () => {
  return (
    <footer className="app-footer">
      <div className="app-footer-inner">
        {/* Fork credit */}
        <div className="app-footer-row">
          <span>Forked from</span>
          <CreditLink href="https://github.com/galihjuansaputra/cheat-clip-pro">cheat-clip-pro</CreditLink>
          <span>and modified by</span>
          <CreditLink href="https://github.com/tsaqifimtinan">Ahmad Tsaqif Imtinan</CreditLink>
        </div>
      </div>
    </footer>
  );
};

export default AppFooter;
