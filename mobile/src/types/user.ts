/** Mirrors backend schemas/user.py: UserRead. */
export interface User {
  id: number;
  phone: string;
  name: string | null;
  avatar_url: string | null;
  rating: number;
  city: string | null;
  district: string | null;
}
