package auth

import (
	"testing"
	"time"

	"golang.org/x/crypto/bcrypt"
)

func TestNewUnusablePasswordHashReturnsValidBcryptHash(t *testing.T) {
	hash, err := newUnusablePasswordHash()
	if err != nil {
		t.Fatalf("newUnusablePasswordHash() error = %v", err)
	}
	if _, err := bcrypt.Cost([]byte(hash)); err != nil {
		t.Fatalf("newUnusablePasswordHash() returned an invalid bcrypt hash: %v", err)
	}
}

func TestAdminTokensCanOutliveUserTokens(t *testing.T) {
	service := New(nil, []byte("01234567890123456789012345678901"), "finsights-auth", 15*time.Minute)
	expectTTL := func(name string, expiresAt time.Time, err error, want time.Duration) {
		t.Helper()
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if got := time.Until(expiresAt); got > want || got < want-time.Minute {
			t.Fatalf("%s expires in %v, want about %v", name, got, want)
		}
	}

	_, expiresAt, err := service.signAdminToken(1, "adminbase")
	expectTTL("admin token by default", expiresAt, err, 15*time.Minute)

	service.SetAdminAccessTTL(2 * time.Hour)
	_, expiresAt, err = service.signAdminToken(1, "adminbase")
	expectTTL("admin token", expiresAt, err, 2*time.Hour)

	user, err := service.issueAccessToken(2, "user@example.com")
	expectTTL("user token", time.UnixMilli(user.GetExpiresAtUnixMs()), err, 15*time.Minute)
}
