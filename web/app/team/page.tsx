"use client";
import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
export default function FormerTeamPage() {
  const router = useRouter();
  useEffect(() => {
    const space = new URLSearchParams(window.location.search).get('space');
    router.replace(`/methods${space ? `?space=${encodeURIComponent(space)}` : ''}`);
  }, [router]);
  return null;
}
