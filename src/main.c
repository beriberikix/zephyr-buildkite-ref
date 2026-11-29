/* SPDX-License-Identifier: Apache-2.0 */

#include <zephyr/kernel.h>

int main(void)
{
	printk("app running on %s\n", CONFIG_BOARD);
	return 0;
}
