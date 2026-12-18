import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api, token, type User } from "./api";

interface AuthValue {
  user: User | null;
  loading: boolean;
  signIn: (username: string, password: string) => Promise<void>;
  /** `path` picks the registration route. Both set the role server-side;
   *  neither takes one from the payload. */
  signUp: (payload: Record<string, unknown>, path?: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!token.get()) {
      setLoading(false);
      return;
    }
    api.get<User>("/api/auth/me/")
      .then(setUser)
      .catch(() => token.clear())
      .finally(() => setLoading(false));
  }, []);

  const signIn = useCallback(async (username: string, password: string) => {
    const result = await api.post<{ token: string; user: User }>("/api/auth/login/", {
      username, password,
    });
    token.set(result.token);
    setUser(result.user);
  }, []);

  const signUp = useCallback(async (
    payload: Record<string, unknown>,
    path = "/api/auth/register/",
  ) => {
    const result = await api.post<{ token: string; user: User }>(path, payload);
    token.set(result.token);
    setUser(result.user);
  }, []);

  const signOut = useCallback(async () => {
    try {
      await api.post("/api/auth/logout/");
    } finally {
      token.clear();
      setUser(null);
    }
  }, []);

  const value = useMemo(
    () => ({ user, loading, signIn, signUp, signOut }),
    [user, loading, signIn, signUp, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
