#include <zephyr/ztest.h>

ZTEST(smoke, test_arith)
{
	zassert_equal(2 + 2, 5, "arithmetic is broken");
}

ZTEST_SUITE(smoke, NULL, NULL, NULL, NULL, NULL);
