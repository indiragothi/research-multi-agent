import { createClient } from '@supabase/supabase-js'

/** Used for login only. All other data goes through our own API. */
export const supabase = createClient(
  import.meta.env.VITE_SUPABASE_URL,
  import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY,
)
