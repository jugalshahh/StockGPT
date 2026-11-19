import { useEffect, useState } from 'react';

const QUERY = '(max-width: 767px)';

/** True on phone-width screens only. Laptops/desktops (768px and wider) always get the regular layout. */
export default function useIsMobile() {
  const [mobile, setMobile] = useState(() => typeof window !== 'undefined' && window.matchMedia?.(QUERY).matches);
  useEffect(() => {
    const mq = window.matchMedia?.(QUERY);
    if (!mq) return undefined;
    const on = () => setMobile(mq.matches);
    on();
    mq.addEventListener?.('change', on);
    return () => mq.removeEventListener?.('change', on);
  }, []);
  return !!mobile;
}
