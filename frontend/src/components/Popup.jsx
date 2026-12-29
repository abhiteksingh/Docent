import { useEffect, useRef } from 'react';
import '../popup.css';

export default function Popup({ label, onClose, children }) {
  const box = useRef(null);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);

  useEffect(() => {
    const previousFocus = document.activeElement;
    const dialog = box.current;
    const controls = () => [...dialog.querySelectorAll('button, a[href], input, textarea, iframe, [tabindex]')]
      .filter(control => control.tabIndex >= 0 && !control.disabled && !control.hidden);
    controls()[0]?.focus();

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        close.current();
      } else if (event.key === 'Tab') {
        const first = controls()[0], last = controls().at(-1), outside = !dialog.contains(document.activeElement);
        if (event.shiftKey ? outside || document.activeElement === first : outside || document.activeElement === last) {
          event.preventDefault();
          (event.shiftKey ? last : first)?.focus();
        }
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      if (previousFocus?.isConnected) previousFocus.focus();
    };
  }, []);

  return (
    <div className="popup">
      <div className="box" ref={box} role="dialog" aria-modal="true" aria-label={label}>{children}</div>
    </div>
  );
}
