"use client";
import { useParams, useSearchParams } from 'next/navigation';
import { MethodDetails } from '@/features/methods/method-details';
import { NewMethod } from '@/features/methods/new-method';

export default function MethodPage() {
  const { name } = useParams<{ name: string }>();
  const version = useSearchParams().get('version');
  // Method IDs always contain a dot, so "new" never names an existing Method.
  if (name === 'new') return <NewMethod />;
  return <MethodDetails key={`${name}@${version ?? ''}`} name={name} version={version} />;
}
