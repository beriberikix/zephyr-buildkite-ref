#include <zephyr/kernel.h>

int main(void)
{
	printk("app running on %s\n", CONFIG_BOARD);
	return 0;
}
