import React from 'react';

export const AppFooter: React.FC = () => {
  return (
    <footer className="app-footer">
      <div className="app-footer-inner">
        <span>Made with love by Galih</span>
        <a
          href="https://johansa.com"
          target="_blank"
          rel="noopener noreferrer"
          className="app-footer-credit"
          onMouseEnter={(e) => {
            e.currentTarget.style.color = '#ff00ff';
            e.currentTarget.style.textShadow = '0 0 10px rgba(255, 0, 255, 0.6)';
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.color = '#f4f4f5';
            e.currentTarget.style.textShadow = 'none';
          }}
        >
          Johansa
        </a>
        <span>Juansaputra</span>  
      </div>
    </footer>
  );
};

export default AppFooter;
