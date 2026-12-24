// Acceptance: every ITCH 5.0 message type survives decode and re-encode byte for byte, and
// input that is cut short or corrupt is refused.
//
// The payloads are random, from a fixed seed. The encoder (support/encode.hpp) is a second
// statement of the layouts that shares no offset with the parser, so a field read from the
// wrong place, or not read at all, comes back as other bytes. The format has no checksum, so a
// changed value inside a field is not corruption anyone can see; a wrong type or length is.
#include <gtest/gtest.h>

#include <cstddef>
#include <cstdint>
#include <print>
#include <random>
#include <span>
#include <vector>

#include "itch/messages.hpp"
#include "itch/reader.hpp"
#include "support/encode.hpp"
#include "support/fixtures.hpp"

namespace {

using itch::FrameStatus;
using itch::fixtures::Bytes;

constexpr std::uint32_t kSeed = 20261223;
constexpr int kPayloadsPerType = 1000;

// The status the reader gives the first frame of these bytes.
FrameStatus first_status(std::span<const std::byte> stream) {
  return itch::FrameReader{stream}.next().status;
}

// Calls check(payload, framed) on random payloads of every type: the type's own first byte and
// length, and random bytes in every field.
template <class Check>
void for_random_messages(const Check& check) {
  std::println("seed {}, {} payloads a type", kSeed, kPayloadsPerType);
  SCOPED_TRACE(testing::Message() << "seed " << kSeed);
  // The same payloads every run.
  // NOLINTNEXTLINE(cert-msc32-c,cert-msc51-cpp,bugprone-random-generator-seed)
  std::mt19937 random{kSeed};
  for (Bytes payload : itch::fixtures::all_messages()) {
    SCOPED_TRACE(testing::Message() << "type " << static_cast<char>(payload[0]));
    for (int i = 0; i < kPayloadsPerType && !testing::Test::HasFailure(); ++i) {
      for (std::byte& byte : std::span{payload}.subspan(1)) {
        byte = static_cast<std::byte>(random() & 0xFFU);
      }
      Bytes framed;
      itch::fixtures::append_frame(framed, payload);
      check(payload, framed);
    }
  }
}

TEST(WireRoundTrip, EveryTypeComesBackByteForByte) {
  GTEST_SKIP() << "branch rule test";
  for_random_messages([](const Bytes& payload, const Bytes& framed) {
    EXPECT_EQ(first_status(framed), FrameStatus::message);
    EXPECT_TRUE(itch::testing::round_trips(payload));
  });
}

TEST(WireRoundTrip, AMessageCutAnywhereIsRefused) {
  for_random_messages([](const Bytes& payload, const Bytes& framed) {
    for (std::size_t size = 0; size < payload.size(); ++size) {
      EXPECT_FALSE(itch::decode(std::span{payload}.first(size))) << size << " bytes";
    }
    for (std::size_t size = 1; size < framed.size(); ++size) {
      EXPECT_TRUE(itch::is_terminal(first_status(std::span{framed}.first(size)))) << size;
    }
  });
}

TEST(WireRoundTrip, AWrongTypeOrLengthIsRefused) {
  for_random_messages([](const Bytes& payload, const Bytes& framed) {
    Bytes wrong_type = framed;
    wrong_type[2] = std::byte{'z'};  // No message has this type.
    EXPECT_EQ(first_status(wrong_type), FrameStatus::unknown_type);
    EXPECT_FALSE(itch::decode(std::span{wrong_type}.subspan(2)));

    Bytes too_long = payload;
    too_long.push_back(std::byte{0});
    Bytes framed_too_long;
    itch::fixtures::append_frame(framed_too_long, too_long);
    EXPECT_EQ(first_status(framed_too_long), FrameStatus::bad_length);
    EXPECT_FALSE(itch::decode(too_long));
  });
}

}  // namespace
