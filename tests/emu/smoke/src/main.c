/* SPDX-License-Identifier: Apache-2.0 */

#include <zephyr/ztest.h>

ZTEST(smoke, test_arith)
{
	zassert_equal(2 + 2, 4, "arithmetic is broken");
}

ZTEST_SUITE(smoke, NULL, NULL, NULL, NULL, NULL);
