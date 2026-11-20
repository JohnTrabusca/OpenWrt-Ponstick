// SPDX-License-Identifier: GPL-2.0
/*
 * Lantiq GRX500 / MaxLinear PRX300 SoC Thermal Driver
 *
 * Based on Intel/Lantiq ltq_thermal.c (Copyright (c) 2017, Intel Corporation)
 * Ported to mainline Linux 6.18 thermal subsystem.
 */

#include <linux/delay.h>
#include <linux/mfd/syscon.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/property.h>
#include <linux/regmap.h>
#include <linux/thermal.h>

#include "thermal_hwmon.h"

struct ltq_thermal_sensor;

struct ltq_thermal_sensor_ops {
	void (*init)(struct ltq_thermal_sensor *s);
	int (*get_temp)(struct ltq_thermal_sensor *s, int *temp);
};

struct ltq_thermal_sensor {
	int id;
	struct thermal_zone_device *tzd;
	const struct ltq_thermal_sensor_ops *ops;
	void *drvdata;
};

struct ltq_thermal {
	struct regmap *chiptop;
	struct device *dev;
	struct ltq_thermal_sensor *sensors;
	u32 count;
};

#define CTRL_REG		0x100
#define DATA_REG		0x104

#define SOC_MASK		0x1
#define SOC_START		1
#define SOC_NC			0

#define TSOVH_INT_EN_MASK	0x8
#define TSOVH_INT_DIS		0

#define CH_SEL_MASK		0x700
#define CH_SEL_OFFSET		8

#define TS_EN_MASK		0x800
#define TS_EN_WORKING		0
#define TS_EN_SHUNT		0x800

#define TS_CODE			0x00000FFF
#define TS_DV			0x80000000

#define TS_REG_OFF		0x10U
#define PRX300_TS_CODE		0x3FFU
#define VSMPLE_NV		0x0
#define CTRL_REG_ID(__x)	(CTRL_REG + ((__x) * TS_REG_OFF))
#define DATA_REG_ID(__x)	(DATA_REG + ((__x) * TS_REG_OFF))
#define TIMEOUT_US		2000

static void ltq_prx300_init(struct ltq_thermal_sensor *sensor)
{
	struct ltq_thermal *priv = sensor->drvdata;

	regmap_write(priv->chiptop, CTRL_REG_ID(sensor->id), SOC_MASK);
}

static int ltq_prx300_get_temp(struct ltq_thermal_sensor *sensor, int *temp)
{
	struct ltq_thermal *priv = sensor->drvdata;
	u32 val = 0;
	int a0 = -49;
	int v1 = 10;
	int v2 = 1000;
	int ts_val;

	/* Configure to temperature channel */
	regmap_write(priv->chiptop, CTRL_REG_ID(sensor->id),
		     SOC_NC | VSMPLE_NV);

	/* Wait for previous data valid flag to clear */
	if (regmap_read_poll_timeout(priv->chiptop, DATA_REG_ID(sensor->id),
				     val, (val & TS_DV) == 0, 10, TIMEOUT_US))
		return -ETIMEDOUT;

	/* Start data conversion */
	regmap_update_bits(priv->chiptop, CTRL_REG_ID(sensor->id),
			   SOC_MASK, SOC_START);

	/* Wait for converted TS code */
	if (regmap_read_poll_timeout(priv->chiptop, DATA_REG_ID(sensor->id),
				     val, (val & TS_DV) != 0, 10, TIMEOUT_US))
		return -ETIMEDOUT;

	regmap_read(priv->chiptop, DATA_REG_ID(sensor->id), &val);
	val &= PRX300_TS_CODE;

	/* Temperature interpolation (millidegrees C) */
	ts_val = a0 * 1000000 + (185858 * ((int)val - v1)) +
		 (-92 * ((int)val - v1) * ((int)val - v2)) + 1;

	*temp = ts_val / 1000;
	return 0;
}

static void ltq_grx500_init(struct ltq_thermal_sensor *sensor)
{
	struct ltq_thermal *priv = sensor->drvdata;

	regmap_update_bits(priv->chiptop, CTRL_REG,
			   SOC_MASK | TSOVH_INT_EN_MASK | TS_EN_MASK,
			   SOC_NC | TSOVH_INT_DIS | TS_EN_SHUNT);
	usleep_range(20, 50);

	regmap_update_bits(priv->chiptop, CTRL_REG, TS_EN_MASK,
			   TS_EN_WORKING);
	usleep_range(160, 300);

	regmap_update_bits(priv->chiptop, CTRL_REG, SOC_MASK, SOC_START);
	usleep_range(100, 200);

	regmap_update_bits(priv->chiptop, CTRL_REG, SOC_MASK | TS_EN_MASK,
			   SOC_NC | TS_EN_SHUNT);
}

static int ltq_grx500_get_temp(struct ltq_thermal_sensor *sensor, int *temp)
{
	struct ltq_thermal *priv = sensor->drvdata;
	u32 reg = 0;
	int a0 = -40;
	int v1 = 3800;
	int v2 = 3421;
	int ret, v, t;

	regmap_update_bits(priv->chiptop, CTRL_REG, CH_SEL_MASK,
			   sensor->id << CH_SEL_OFFSET);
	regmap_update_bits(priv->chiptop, CTRL_REG, SOC_MASK | TS_EN_MASK,
			   SOC_START | TS_EN_WORKING);

	ret = regmap_read_poll_timeout(priv->chiptop, DATA_REG, reg,
				       (reg & TS_DV) != 0, 50, TIMEOUT_US);

	regmap_update_bits(priv->chiptop, CTRL_REG, SOC_MASK | TS_EN_MASK,
			   SOC_NC | TS_EN_SHUNT);
	if (ret)
		return ret;

	v = reg & TS_CODE;
	t = a0 * 1000000 + (-435356 * (v - v1)) +
	    (-360 * (v - v1) * (v - v2)) + 1;

	*temp = t / 1000;
	return 0;
}

static const struct ltq_thermal_sensor_ops ltq_grx500_ops = {
	.init = ltq_grx500_init,
	.get_temp = ltq_grx500_get_temp,
};

static const struct ltq_thermal_sensor_ops ltq_prx300_ops = {
	.init = ltq_prx300_init,
	.get_temp = ltq_prx300_get_temp,
};

static int ltq_thermal_get_temp(struct thermal_zone_device *tz, int *temp)
{
	struct ltq_thermal_sensor *sensor = thermal_zone_device_priv(tz);

	if (!sensor || !sensor->ops)
		return -EINVAL;

	return sensor->ops->get_temp(sensor, temp);
}

static const struct thermal_zone_device_ops ltq_thermal_ops = {
	.get_temp = ltq_thermal_get_temp,
};

static const struct of_device_id ltq_thermal_match[] = {
	{
		.compatible = "lantiq,ts-xrx500",
		.data = &ltq_grx500_ops,
	},
	{
		.compatible = "intel,ts-prx300",
		.data = &ltq_prx300_ops,
	},
	{ /* sentinel */ },
};
MODULE_DEVICE_TABLE(of, ltq_thermal_match);

static int ltq_thermal_probe(struct platform_device *pdev)
{
	struct ltq_thermal *priv;
	struct device_node *node = pdev->dev.of_node;
	const struct ltq_thermal_sensor_ops *sens_ops;
	u32 i;

	sens_ops = of_device_get_match_data(&pdev->dev);
	if (!sens_ops)
		return -ENODEV;

	priv = devm_kzalloc(&pdev->dev, sizeof(*priv), GFP_KERNEL);
	if (!priv)
		return -ENOMEM;

	priv->dev = &pdev->dev;
	platform_set_drvdata(pdev, priv);

	priv->chiptop = syscon_regmap_lookup_by_phandle(node, "intel,syscon");
	if (IS_ERR(priv->chiptop)) {
		dev_err(&pdev->dev, "Failed to find intel,syscon regmap\n");
		return PTR_ERR(priv->chiptop);
	}

	device_property_read_u32(&pdev->dev, "#thermal-sensor-cells",
				 &priv->count);
	priv->count++;

	priv->sensors = devm_kcalloc(&pdev->dev, priv->count,
				     sizeof(*priv->sensors), GFP_KERNEL);
	if (!priv->sensors)
		return -ENOMEM;

	for (i = 0; i < priv->count; i++) {
		struct ltq_thermal_sensor *sensor = &priv->sensors[i];

		sensor->id = (int)i;
		sensor->drvdata = priv;
		sensor->ops = sens_ops;

		sensor->ops->init(sensor);

		sensor->tzd = devm_thermal_of_zone_register(&pdev->dev, (int)i,
							    sensor,
							    &ltq_thermal_ops);
		if (IS_ERR(sensor->tzd)) {
			dev_err(&pdev->dev,
				"Failed to register thermal zone %u: %ld\n",
				i, PTR_ERR(sensor->tzd));
			return PTR_ERR(sensor->tzd);
		}

		devm_thermal_add_hwmon_sysfs(&pdev->dev, sensor->tzd);
	}

	dev_info(&pdev->dev, "Lantiq/PRX300 thermal driver registered (%u sensors)\n",
		 priv->count);
	return 0;
}

static struct platform_driver ltq_thermal_driver = {
	.probe = ltq_thermal_probe,
	.driver = {
		.name = "ltq_thermal",
		.of_match_table = ltq_thermal_match,
	},
};
module_platform_driver(ltq_thermal_driver);

MODULE_DESCRIPTION("Lantiq GRX500 / MaxLinear PRX300 SoC Thermal Driver");
MODULE_LICENSE("GPL");
