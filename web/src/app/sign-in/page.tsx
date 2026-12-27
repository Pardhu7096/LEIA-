import { AccountPage } from "@/components/customer-account";

export const metadata = { title: "Sign In", robots: { index: false } };

export default function Page() {
  return <AccountPage mode="login" />;
}
