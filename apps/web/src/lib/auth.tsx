"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  apiRequest,
  clearStoredTokens,
  getStoredTokens,
  setStoredTokens,
  type AuthTokenResponse,
  type BookItem,
  type MembershipSummary,
  type MeResponse,
  type TenantSummary,
  type UserSummary,
} from "@/lib/api";

const ACTIVE_BOOK_KEY = "finbox.active_book_id";
const FAVORITES_KEY = "finbox.favorites";

export interface AuthState {
  initialized: boolean;
  user: UserSummary | null;
  tenant: TenantSummary | null;
  role: string | null;
  memberships: MembershipSummary[];
  books: BookItem[];
  activeBook: BookItem | null;
  favorites: string[];
  setActiveBook: (book: BookItem | null) => void;
  toggleFavorite: (path: string) => void;
  refreshBooks: (selectBookId?: string) => Promise<BookItem[]>;
  refreshSession: () => Promise<boolean>;
  login: (email: string, password: string) => Promise<BookItem[]>;
  register: (payload: {
    email: string;
    password: string;
    full_name: string;
    tenant_name: string;
    phone?: string;
  }) => Promise<BookItem[]>;
  logout: () => Promise<void>;
  switchTenant: (tenantId: string) => Promise<void>;
  clearSession: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [initialized, setInitialized] = useState(false);
  const [user, setUser] = useState<UserSummary | null>(null);
  const [tenant, setTenant] = useState<TenantSummary | null>(null);
  const [role, setRole] = useState<string | null>(null);
  const [memberships, setMemberships] = useState<MembershipSummary[]>([]);
  const [books, setBooks] = useState<BookItem[]>([]);
  const [activeBook, setActiveBookState] = useState<BookItem | null>(null);
  const [favorites, setFavorites] = useState<string[]>(["/accounts", "/opening-balances"]);

  const setActiveBook = useCallback((book: BookItem | null) => {
    setActiveBookState(book);
    if (typeof window === "undefined") return;
    if (book) {
      window.localStorage.setItem(ACTIVE_BOOK_KEY, book.id);
    } else {
      window.localStorage.removeItem(ACTIVE_BOOK_KEY);
    }
  }, []);

  const toggleFavorite = useCallback((path: string) => {
    setFavorites((prev) => {
      const next = prev.includes(path) ? prev.filter((item) => item !== path) : [...prev, path];
      if (typeof window !== "undefined") {
        window.localStorage.setItem(FAVORITES_KEY, JSON.stringify(next));
      }
      return next;
    });
  }, []);

  const refreshBooks = useCallback(
    async (selectBookId?: string): Promise<BookItem[]> => {
      const list = await apiRequest<BookItem[]>("/books");
      setBooks(list);
      const savedId =
        selectBookId ??
        (typeof window !== "undefined" ? window.localStorage.getItem(ACTIVE_BOOK_KEY) : null);
      const picked =
        (savedId ? list.find((b) => b.id === savedId) : undefined) ?? list[0] ?? null;
      setActiveBook(picked);
      return list;
    },
    [setActiveBook],
  );

  const applyTokenPayload = useCallback((data: AuthTokenResponse) => {
    setStoredTokens(data.access_token, data.refresh_token, data.active_tenant.id);
    setUser(data.user);
    setTenant(data.active_tenant);
    setRole(data.active_role);
    setMemberships(data.memberships);
  }, []);

  const refreshSession = useCallback(async (): Promise<boolean> => {
    const { accessToken } = getStoredTokens();
    if (!accessToken) {
      setUser(null);
      setTenant(null);
      setRole(null);
      setMemberships([]);
      setBooks([]);
      setActiveBook(null);
      return false;
    }
    try {
      const me = await apiRequest<MeResponse>("/auth/me");
      setUser(me.user);
      setTenant(me.active_tenant);
      setRole(me.active_role);
      setMemberships(me.memberships);
      await refreshBooks();
      return true;
    } catch {
      clearStoredTokens();
      setUser(null);
      setTenant(null);
      setRole(null);
      setMemberships([]);
      setBooks([]);
      setActiveBook(null);
      return false;
    }
  }, [refreshBooks, setActiveBook]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const rawFavs = window.localStorage.getItem(FAVORITES_KEY);
      if (rawFavs) {
        try {
          const parsed = JSON.parse(rawFavs);
          if (Array.isArray(parsed)) {
            setFavorites(parsed.filter((v): v is string => typeof v === "string"));
          }
        } catch {
          // 忽略损坏的本地缓存
        }
      }
    }
    void refreshSession().finally(() => setInitialized(true));
  }, [refreshSession]);

  const login = useCallback(
    async (email: string, password: string): Promise<BookItem[]> => {
      const data = await apiRequest<AuthTokenResponse>("/auth/login", {
        method: "POST",
        auth: false,
        body: { email, password },
      });
      applyTokenPayload(data);
      return refreshBooks();
    },
    [applyTokenPayload, refreshBooks],
  );

  const register = useCallback(
    async (payload: {
      email: string;
      password: string;
      full_name: string;
      tenant_name: string;
      phone?: string;
    }): Promise<BookItem[]> => {
      const data = await apiRequest<AuthTokenResponse>("/auth/register", {
        method: "POST",
        auth: false,
        body: payload,
      });
      applyTokenPayload(data);
      return refreshBooks();
    },
    [applyTokenPayload, refreshBooks],
  );

  const clearSession = useCallback(() => {
    clearStoredTokens();
    if (typeof window !== "undefined") {
      window.localStorage.removeItem(ACTIVE_BOOK_KEY);
    }
    setUser(null);
    setTenant(null);
    setRole(null);
    setMemberships([]);
    setBooks([]);
    setActiveBookState(null);
  }, []);

  const logout = useCallback(async () => {
    const { refreshToken } = getStoredTokens();
    if (refreshToken) {
      try {
        await apiRequest("/auth/logout", {
          method: "POST",
          auth: false,
          body: { refresh_token: refreshToken },
        });
      } catch {
        // 登出接口异常仍清理本地凭证
      }
    }
    clearSession();
  }, [clearSession]);

  const switchTenant = useCallback(
    async (tenantId: string) => {
      const { refreshToken } = getStoredTokens();
      if (!refreshToken) {
        throw new Error("当前会话缺少刷新令牌，请重新登录");
      }
      const data = await apiRequest<AuthTokenResponse>("/auth/refresh", {
        method: "POST",
        auth: false,
        body: { refresh_token: refreshToken, tenant_id: tenantId },
      });
      if (typeof window !== "undefined") {
        window.localStorage.removeItem(ACTIVE_BOOK_KEY);
      }
      applyTokenPayload(data);
      await refreshBooks();
    },
    [applyTokenPayload, refreshBooks],
  );

  const value = useMemo<AuthState>(
    () => ({
      initialized,
      user,
      tenant,
      role,
      memberships,
      books,
      activeBook,
      favorites,
      setActiveBook,
      toggleFavorite,
      refreshBooks,
      refreshSession,
      login,
      register,
      logout,
      switchTenant,
      clearSession,
    }),
    [
      initialized,
      user,
      tenant,
      role,
      memberships,
      books,
      activeBook,
      favorites,
      setActiveBook,
      toggleFavorite,
      refreshBooks,
      refreshSession,
      login,
      register,
      logout,
      switchTenant,
      clearSession,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth 必须在 AuthProvider 内部使用");
  }
  return ctx;
}
